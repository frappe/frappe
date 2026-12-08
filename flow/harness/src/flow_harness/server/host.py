"""Run the flow server: in its own process (`flow serve`), or on a thread of a host process.

A host process, such as Frappe's single process runner, serves its own app on the main
thread. `ServerThread` serves Flow next to it on a unix socket, with an event loop of its
own, so the two apps share one interpreter but no loop."""

from __future__ import annotations

import logging
import socket
import threading
import time
from typing import TYPE_CHECKING

import uvicorn

from flow_harness.server.app import create_app
from flow_harness.server.policy import ServerPolicy, resolve_policy
from flow_harness.server.tenants import TenantTemplate, load_tenants
from flow_harness.session.store import SessionStore

if TYPE_CHECKING:
	from fastapi import FastAPI

	from flow_harness.server.redis_sink import RedisEventSink

logger = logging.getLogger("flow")


def build(
	data_dir: str,
	policy: ServerPolicy,
	*,
	tenants: TenantTemplate | None = None,
	auth_token: str | None = None,
	sink: RedisEventSink | None = None,
	extension_paths: list[str] | None = None,
	extensions_enabled: bool = True,
) -> tuple[FastAPI, SessionStore]:
	"""The app and the session store of one flow server."""
	store = SessionStore(
		data_dir,
		event_sink=sink,
		extension_paths=extension_paths,
		# the deployed profile skips ~/.flow/extensions; explicit paths are an operator opt-in
		extensions_enabled=policy.extensions and extensions_enabled,
		tool_allowlist=policy.tool_allowlist,
		callback_hosts=policy.callback_hosts,
	)
	app = create_app(
		store,
		auth_token=auth_token,
		tenants=tenants,
		policy=policy,
		lifespan=sink.lifespan if sink else None,
	)
	return app, store


def build_multi_tenant(
	data_dir: str,
	tenants: str,
	*,
	policy_overrides: str | None = None,
	redis_url: str | None = None,
) -> tuple[FastAPI, SessionStore]:
	"""The deployed, multi-tenant server that a host process embeds. The arguments have the
	formats of FLOW_TENANTS, FLOW_POLICY and FLOW_REDIS_URL. A bad value raises ValueError."""
	policy = resolve_policy("deployed", overrides=policy_overrides)
	try:
		template = load_tenants(tenants)
	except ValueError as error:
		raise ValueError(f"cannot load the tenants: {error}") from None
	sink = None
	if redis_url:
		from flow_harness.server.redis_sink import RedisEventSink

		sink = RedisEventSink(redis_url)
	app, store = build(data_dir, policy, tenants=template, sink=sink)
	for diagnostic in store.extension_runtime.diagnostics:
		logger.warning("extension %s: %s", diagnostic.severity, diagnostic.message)
	return app, store


class FlowServer(uvicorn.Server):
	"""Uvicorn, with the event streams ended first on shutdown: they would otherwise
	hold the graceful wait open (forever without a timeout).
	With `idle_exit`, it stops after that many seconds without a request or a running session."""

	def __init__(self, config: uvicorn.Config, store: SessionStore, *, idle_exit: int = 0):
		super().__init__(config)
		self.store = store
		self.idle_exit = idle_exit
		self.seen_requests = 0
		self.active_at = time.monotonic()

	async def on_tick(self, counter: int) -> bool:
		if self.idle_exit and counter % 10 == 0:
			state = self.server_state
			if state.total_requests != self.seen_requests or state.connections or self.store.has_running():
				self.seen_requests, self.active_at = state.total_requests, time.monotonic()
			elif time.monotonic() - self.active_at > self.idle_exit:
				return True
		return await super().on_tick(counter)

	async def shutdown(self, sockets=None) -> None:
		self.store.closing.set()
		await super().shutdown(sockets)


class ServerThread:
	"""A flow server on a daemon thread, for a process that runs other servers too.

	Uvicorn installs signal handlers only on the main thread, so the host keeps its own
	signals and calls stop() when it shuts down."""

	def __init__(self, app: FastAPI, store: SessionStore, sock: socket.socket, *, shutdown_seconds: float):
		self.store = store
		self.sock = sock
		self.server = FlowServer(
			uvicorn.Config(
				app,
				log_config=None,
				access_log=False,
				timeout_graceful_shutdown=shutdown_seconds,
			),
			store,
		)
		self.thread = threading.Thread(target=self._serve, name="flow-server", daemon=True)

	def start(self, timeout: float = 30) -> None:
		"""Start the server and wait until it accepts connections. Raises RuntimeError
		when it stops during startup or does not start in time."""
		self.thread.start()
		deadline = time.monotonic() + timeout
		while not self.server.started:
			if not self.thread.is_alive():
				raise RuntimeError("the flow server stopped during startup; see the log")
			if time.monotonic() > deadline:
				self.stop()
				raise RuntimeError(f"the flow server did not start in {timeout:g}s")
			time.sleep(0.05)

	def stop(self) -> None:
		"""Stop accepting connections and end the open event streams. Uvicorn looks at the
		flag on its own loop, thus a call from a different thread is safe."""
		self.server.should_exit = True

	def wait(self, timeout: float) -> None:
		self.thread.join(timeout)
		if self.thread.is_alive():
			logger.warning("the flow server did not stop in %.0fs", timeout)

	@property
	def is_busy(self) -> bool:
		"""A session runs a turn, so a restart now would cut it."""
		return self.store.has_running()

	def _serve(self) -> None:
		try:
			self.server.run(sockets=[self.sock])
		except BaseException:
			# a thread's exception goes to stderr only; the host's log must have it
			logger.exception("the flow server stopped")
		finally:
			self.sock.close()
