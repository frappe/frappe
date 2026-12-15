"""A model that calls its provider's API itself: plain HTTP, answered by a stream of `data:` lines.

What the request formats share: one attempt, its retries, and reading the stream. Each
format supplies its payload, its headers and the assembler that reads its chunks.
"""

from __future__ import annotations

import abc
import functools
import json
import ssl
import sys
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from typing import Any, Protocol

import httpx

from flow_harness.events import AnyEvent, AssistantMessage, ToolCall, Usage
from flow_harness.model.base import Model, ModelRequest
from flow_harness.model.cancellation import ModelCancelled, await_with_cancellation, iterate_with_cancellation
from flow_harness.model.catalog import ModelFacts
from flow_harness.model.errors import (
	ProviderError,
	normalize_provider_error,
	provider_error_detail,
	provider_error_from_http,
)
from flow_harness.model.retry import run_with_retries

# seconds of silence from the provider that end one attempt; a model's `timeout` param overrides it
IDLE_TIMEOUT_SECONDS = 120.0


class ResponseAssembler(Protocol):
	"""Puts one streamed answer back together, a chunk at a time."""

	finish_reason: str | None  # None until the provider says why the answer ended

	def add_chunk(self, chunk: Mapping[str, Any]) -> list[AnyEvent]:
		"""Fold one chunk into the answer; return the live events it produced."""
		...

	def assistant_message(self, model: ProviderApiModel) -> AssistantMessage: ...

	def usage(self, facts: ModelFacts | None) -> Usage: ...


class ProviderApiModel(Model):
	path: str  # the endpoint, under the provider's base URL

	def __init__(
		self,
		name: str,
		*,
		provider: str,
		unprefixed_model_id: str,
		api_base: str,
		api_key: str | None = None,
		headers: dict[str, str] | None = None,
		params: dict[str, Any] | None = None,
		facts: ModelFacts | None = None,
		client: httpx.AsyncClient | None = None,
	):
		self.name = name
		self.model = name
		self.provider = provider
		self._unprefixed_model_id = unprefixed_model_id  # the provider's own name for the model
		base = api_base.rstrip("/").removesuffix(self.path)
		if self.path.startswith("/v1/"):
			base = base.removesuffix("/v1")
		self._url = f"{base}{self.path}"
		self._api_key = api_key.strip() if api_key else None
		params = dict(params or {})
		self._headers = {**(headers or {}), **(params.pop("headers", None) or {})}
		self._params = params
		self._facts = facts
		self._client = client

	@property
	def supports_images(self) -> bool | None:
		return self._facts.supports_images if self._facts else None

	@property
	def context_window(self) -> int | None:
		return self._facts.context_window if self._facts else None

	@property
	def max_output_tokens(self) -> int | None:
		return self._facts.max_output_tokens if self._facts else None

	async def run(self, request: ModelRequest) -> AsyncIterator[AnyEvent]:
		call_params = dict(request.params or {})
		if self._facts is None and call_params.get("reasoning_effort") != "off":
			# an unlisted model thinks only as its own params say
			call_params.pop("reasoning_effort", None)
		params = {**self._params, **call_params}
		timeout = float(params.pop("timeout", None) or IDLE_TIMEOUT_SECONDS)
		payload = self._payload(request, params)
		# only tests pass a client; one made here is closed when the call ends
		owns_client = self._client is None
		client = self._client or httpx.AsyncClient(verify=_ssl_context())

		def start_attempt() -> AsyncIterator[AnyEvent]:
			return self._response(request, payload, client, timeout)

		try:
			async for event in run_with_retries(
				start_attempt,
				cancellation=request.cancellation,
				refresh_auth=self._credential_refresh(),
				provider=self.provider,
			):
				yield event
		except ModelCancelled:
			yield self.aborted_message()
			yield Usage()
		finally:
			if owns_client:
				await client.aclose()

	@abc.abstractmethod
	def _payload(self, request: ModelRequest, params: dict[str, Any]) -> dict[str, Any]:
		"""The request body; it must ask for a stream."""

	@abc.abstractmethod
	def _request_headers(self) -> dict[str, str]: ...

	@abc.abstractmethod
	def _assembler(self, request: ModelRequest) -> ResponseAssembler: ...

	def _credential_refresh(self) -> Callable[[], Awaitable[None]] | None:
		"""What to await, once, when the provider rejects the key; only a provider that signs
		in has one."""
		return None

	async def _response(
		self, request: ModelRequest, payload: dict[str, Any], client: httpx.AsyncClient, timeout: float
	) -> AsyncIterator[AnyEvent]:
		"""One provider attempt."""
		if request.cancellation is not None and request.cancellation.is_set():
			raise ModelCancelled
		headers = self._request_headers()
		if "content-type" not in {name.lower() for name in headers}:
			headers = {**headers, "content-type": "application/json"}
		stream_context = client.stream(
			"POST",
			self._url,
			# escaped: httpx's encoder fails on half an emoji
			content=json.dumps(payload, separators=(",", ":")).encode(),
			headers=headers,
			timeout=timeout,
			follow_redirects=True,
		)
		response: httpx.Response | None = None
		try:
			response = await await_with_cancellation(stream_context.__aenter__(), request.cancellation)
			assert response is not None
			if not response.is_success:
				body = await await_with_cancellation(response.aread(), request.cancellation)
				raise provider_error_from_http(
					status_code=response.status_code,
					provider=self.provider,
					body=body,
					headers=response.headers,
				)
			assembler = self._assembler(request)
			try:
				# keep-alive lines reach the socket but are not chunks, so the silence is timed here too
				chunks = iterate_with_cancellation(self._chunks(response), request.cancellation, timeout)
				async for chunk in chunks:
					if chunk.get("error"):
						raise _stream_error(chunk, self.provider)
					for event in assembler.add_chunk(chunk):
						yield event
			except ModelCancelled:
				assembler.finish_reason = "aborted"  # an aborted turn keeps its partial content
			except (httpx.HTTPError, TimeoutError, ProviderError):
				# the answer is whole once its finish reason is in: only the usage after it is lost
				if assembler.finish_reason is None:
					raise
			if assembler.finish_reason is None:
				raise ProviderError(
					kind="transport",
					retryable=True,
					status_code=None,
					provider=self.provider,
					detail="The stream ended before the answer was finished",
				)
			yield assembler.assistant_message(self)
			yield assembler.usage(self._facts)
		except (httpx.LocalProtocolError, UnicodeEncodeError):
			# httpx's message quotes the header, which may be the key
			raise ProviderError(
				kind="invalid_request",
				retryable=False,
				status_code=None,
				provider=self.provider,
				detail="The request could not be sent: the API key or a header has a character that is not allowed",
			) from None
		except (httpx.HTTPError, TimeoutError) as exc:
			raise normalize_provider_error(exc, provider=self.provider) from exc
		finally:
			if response is not None:
				await stream_context.__aexit__(*sys.exc_info())

	def _chunks(self, response: httpx.Response) -> AsyncIterator[dict]:
		"""The chunks of the stream."""
		return _iter_chunks(response)


def _stream_error(chunk: Mapping[str, Any], provider: str) -> ProviderError:
	"""An in-stream error; OpenRouter and Gemini give an HTTP status as its code."""
	error = chunk["error"]
	code = error.get("code") if isinstance(error, Mapping) else None
	if isinstance(code, int) and not isinstance(code, bool) and 100 <= code < 600:
		return provider_error_from_http(status_code=code, provider=provider, body=chunk)
	detail = provider_error_detail(chunk) or "The provider ended the stream with an error"
	return normalize_provider_error(RuntimeError(detail), provider=provider)


@functools.cache
def _ssl_context() -> ssl.SSLContext:
	"""One for the process: a client given none loads the certificate bundle again, about
	0.7 MB that is slow to be freed."""
	return httpx.create_ssl_context()


async def _iter_chunks(response: httpx.Response) -> AsyncIterator[dict]:
	"""The JSON object of each `data:` line, up to `[DONE]`."""
	async for line in _iter_lines(response):
		if not line.startswith("data:"):
			continue
		data = line.removeprefix("data:").strip()
		if data == "[DONE]":
			return
		try:
			chunk = json.loads(data)
		except ValueError:
			continue
		if isinstance(chunk, dict):
			yield chunk


async def _iter_lines(response: httpx.Response) -> AsyncIterator[str]:
	"""Lines ended by a newline alone: httpx's own reader also splits at characters, such
	as U+2028, that JSON may hold unescaped."""
	rest = ""
	async for text in response.aiter_text():
		*lines, rest = (rest + text).split("\n")
		for line in lines:
			yield line
	if rest:
		yield rest


def _build_tool_call(call_id: str, name: str, raw_args: str) -> ToolCall:
	"""Arguments that are not a JSON object become a `ToolCall.error` the agent feeds back
	to the model, not an exception."""
	if not raw_args:
		return ToolCall(id=call_id, name=name, arguments={})
	try:
		parsed = json.loads(raw_args)
	except ValueError:
		msg = f"Invalid JSON in arguments for {name!r}; resend the call with valid JSON."
		return ToolCall(id=call_id, name=name, arguments={}, error=msg)
	if not isinstance(parsed, dict):
		msg = f"Arguments for {name!r} must be a JSON object."
		return ToolCall(id=call_id, name=name, arguments={}, error=msg)
	return ToolCall(id=call_id, name=name, arguments=parsed)


def _integer(value: Any) -> int:
	return value if isinstance(value, int) and not isinstance(value, bool) else 0
