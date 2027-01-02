"""Lifecycle tests for the daemons behind bare `flow` — real subprocesses, no TUI."""

import os
import socket
import stat
import subprocess
import time

import httpx
import pytest

from flow_harness.cli.daemon import _SERVE_ARGV, bind_unix, inherited_socket, spawn_private, teardown
from flow_harness.config import UDS_URL


def _client(d, **kw):
	return httpx.Client(base_url=UDS_URL, transport=httpx.HTTPTransport(uds=d.socket_path), **kw)


def test_private_daemon_requires_its_token_and_stops_on_teardown(tmp_path, monkeypatch):
	# A Frappe bench provides its own `flow`; the daemon must never import it,
	# including when its CLI launches a fresh Python process.
	package = tmp_path / "flow"
	package.mkdir()
	(package / "__init__.py").write_text('raise AssertionError("imported the other flow package")\n')
	pythonpath = os.pathsep.join(filter(None, (str(tmp_path), os.environ.get("PYTHONPATH"))))
	monkeypatch.setenv("PYTHONPATH", pythonpath)
	d = spawn_private(str(tmp_path / "data"), timeout=15.0)
	try:
		with _client(d, timeout=5.0) as http:
			assert http.get("/healthz").json() == {"ok": True}
			assert http.get("/sessions").status_code == 401
			response = http.get("/sessions", headers={"Authorization": f"Bearer {d.token}"})
			assert response.status_code == 200
			assert response.json() == {"sessions": []}
	finally:
		teardown(d)
	assert d.process.poll() is not None
	assert not os.path.exists(d.socket_path)
	with _client(d, timeout=1.0) as http, pytest.raises(httpx.TransportError):
		http.get("/healthz")


def test_orphaned_daemon_exits_on_parent_death(tmp_path):
	d = spawn_private(str(tmp_path / "data"), timeout=15.0)
	try:
		# the parent dying — even by SIGKILL — closes its end of the stdin pipe
		assert d.process.stdin is not None
		d.process.stdin.close()
		deadline = time.monotonic() + 2.0
		while time.monotonic() < deadline and d.process.poll() is None:
			time.sleep(0.05)
		assert d.process.poll() is not None
	finally:
		teardown(d)


@pytest.mark.parametrize("listen_pid", [None, "1"])
def test_a_socket_passed_to_another_process_is_not_taken(monkeypatch, listen_pid):
	monkeypatch.setenv("LISTEN_FDS", "1")
	if listen_pid is None:
		monkeypatch.delenv("LISTEN_PID", raising=False)
	else:
		monkeypatch.setenv("LISTEN_PID", listen_pid)

	assert inherited_socket() is None


def test_a_daemon_started_on_its_socket_exits_when_idle_and_leaves_the_socket(tmp_path):
	path = str(tmp_path / "flow.sock")
	listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
	listener.bind(path)
	listener.listen()

	def pass_as_systemd_does():
		os.dup2(listener.fileno(), 3)
		os.set_inheritable(3, True)

	process = subprocess.Popen(
		[
			"/bin/sh",
			"-c",
			'LISTEN_PID=$$ exec "$0" "$@"',  # exec keeps the shell's pid, which LISTEN_PID must name
			*_SERVE_ARGV,
			*("--uds", path, "--data-dir", str(tmp_path / "data"), "--profile", "local"),
		],
		env=os.environ | {"LISTEN_FDS": "1", "FLOW_IDLE_EXIT_SECONDS": "1"},
		preexec_fn=pass_as_systemd_does,
		close_fds=False,
		stdout=subprocess.DEVNULL,
		stderr=subprocess.DEVNULL,
	)
	try:
		with httpx.Client(base_url=UDS_URL, transport=httpx.HTTPTransport(uds=path), timeout=15.0) as http:
			assert http.get("/healthz").json() == {"ok": True}
		assert process.wait(timeout=15) == 0
		with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as probe:
			probe.connect(path)  # still the held socket, so the next request starts a daemon again
	finally:
		if process.poll() is None:
			process.kill()
		listener.close()


def test_bind_unix_listens_and_replaces_stale_file(tmp_path):
	path = str(tmp_path / "daemon.sock")
	(tmp_path / "daemon.sock").write_text("stale")
	sock = bind_unix(path)
	try:
		mode = os.stat(path).st_mode
		assert stat.S_ISSOCK(mode)
		assert stat.S_IMODE(mode) == 0o600
		with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as probe:
			probe.connect(path)
	finally:
		sock.close()
