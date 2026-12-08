"""OpenAI's chat completions API over plain HTTP: the request most providers accept.

`_openai_messages` writes the transcript as the request's messages, and `_ResponseAssembler` puts
one streamed answer back into ordered content blocks.
"""

from __future__ import annotations

import functools
import json
import ssl
import sys
from collections.abc import AsyncIterator, Mapping
from dataclasses import dataclass, field
from typing import Any

import httpx

from flow_harness.events import (
	AnyEvent,
	AssistantMessage,
	StopReason,
	TextContent,
	TextDelta,
	ThinkingContent,
	ThinkingDelta,
	ToolCall,
	ToolCallStarted,
	ToolResult,
	Usage,
	UserMessage,
)
from flow_harness.model.base import Model, ModelRequest
from flow_harness.model.cancellation import ModelCancelled, await_with_cancellation, iterate_with_cancellation
from flow_harness.model.catalog import ModelFacts
from flow_harness.model.content import (
	ResolvedImage,
	resolve_tool_images,
	resolve_user_content,
	tool_result_text,
)
from flow_harness.model.errors import (
	ProviderError,
	normalize_provider_error,
	provider_error_detail,
	provider_error_from_http,
)
from flow_harness.model.retry import run_with_retries
from flow_harness.model.tool_display import tool_call_display_ready_event, with_tool_call_displays

# seconds of silence from the provider that end one attempt; a model's `timeout` param overrides it
IDLE_TIMEOUT_SECONDS = 120.0


class ChatCompletionsModel(Model):
	api = "chat_completions"

	def __init__(
		self,
		name: str,
		*,
		provider: str,
		model_id: str,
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
		self._model_id = model_id  # the provider's own name for the model
		self._url = f"{api_base.rstrip('/')}/chat/completions"
		self._api_key = api_key
		self._headers = headers or {}
		self._params = params or {}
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
		params = {**self._params, **(request.params or {})}
		timeout = float(params.pop("timeout", None) or IDLE_TIMEOUT_SECONDS)
		payload = self._payload(request, params)
		# only tests pass a client; one made here is closed when the call ends
		owns_client = self._client is None
		client = self._client or httpx.AsyncClient(verify=_ssl_context())

		def start_attempt() -> AsyncIterator[AnyEvent]:
			return self._response(request, payload, client, timeout)

		try:
			async for event in run_with_retries(
				start_attempt, cancellation=request.cancellation, provider=self.provider
			):
				yield event
		except ModelCancelled:
			yield self.aborted_message()
			yield Usage()
		finally:
			if owns_client:
				await client.aclose()

	def _payload(self, request: ModelRequest, params: dict[str, Any]) -> dict[str, Any]:
		payload: dict[str, Any] = {
			"model": self._model_id,
			"messages": _openai_messages(request, self),
			**params,
			# always read as a stream; the usage comes in its last chunk
			"stream": True,
			"stream_options": {"include_usage": True},
		}
		if request.tools:
			payload["tools"] = request.tools
		if request.max_output_tokens is not None:
			payload["max_completion_tokens"] = request.max_output_tokens
		return payload

	def _request_headers(self) -> dict[str, str]:
		if not self._api_key:
			return self._headers
		return {**self._headers, "Authorization": f"Bearer {self._api_key}"}

	async def _response(
		self, request: ModelRequest, payload: dict[str, Any], client: httpx.AsyncClient, timeout: float
	) -> AsyncIterator[AnyEvent]:
		"""One provider attempt."""
		if request.cancellation is not None and request.cancellation.is_set():
			raise ModelCancelled
		stream_context = client.stream(
			"POST",
			self._url,
			json=payload,
			headers=self._request_headers(),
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
			assembler = _ResponseAssembler(
				emit_deltas=request.stream, tool_display_templates=request.tool_display_templates
			)
			try:
				# keep-alive lines reach the socket but are not chunks, so the silence is timed here too
				chunks = iterate_with_cancellation(_iter_chunks(response), request.cancellation, timeout)
				async for chunk in chunks:
					if chunk.get("error"):
						detail = provider_error_detail(chunk) or "The provider ended the stream with an error"
						raise normalize_provider_error(RuntimeError(detail), provider=self.provider)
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
		except (httpx.HTTPError, TimeoutError) as exc:
			raise normalize_provider_error(exc, provider=self.provider) from exc
		finally:
			if response is not None:
				await stream_context.__aexit__(*sys.exc_info())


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


@dataclass(slots=True)
class _ResponseAssembler:
	"""Puts one streamed answer back into ordered content blocks.

	A tool call arrives in fragments tagged with its position in the answer, so `blocks`
	holds that position until the call is whole.
	"""

	emit_deltas: bool
	tool_display_templates: Mapping[str, str]
	blocks: list[TextContent | ThinkingContent | int] = field(default_factory=list)
	partial_calls: dict[int, dict[str, str]] = field(default_factory=dict)  # position -> id, name, arguments
	announced_calls: set[int] = field(default_factory=set)
	ready_calls: set[int] = field(default_factory=set)
	raw_usage: Mapping[str, Any] | None = None
	finish_reason: str | None = None
	response_id: str | None = None
	response_model: str | None = None

	def add_chunk(self, chunk: Mapping[str, Any]) -> list[AnyEvent]:
		"""Fold one chunk into the answer; return the live events it produced."""
		self.response_id = self.response_id or chunk.get("id")
		self.response_model = self.response_model or chunk.get("model")
		if isinstance(chunk.get("usage"), Mapping):
			self.raw_usage = chunk["usage"]  # some providers send a running count: the last one stands
		choices = chunk.get("choices")
		if not choices:
			return []
		delta = choices[0].get("delta") or {}
		self.finish_reason = choices[0].get("finish_reason") or self.finish_reason
		events = self._add_reasoning(delta) + self._add_text(delta) + self._add_tool_calls(delta)
		if self.finish_reason is not None:
			events += self._ready_tool_calls(allow_empty=True)
		return events if self.emit_deltas else []

	def _add_reasoning(self, delta: Mapping[str, Any]) -> list[AnyEvent]:
		# the field's name differs by provider
		text = delta.get("reasoning_content") or delta.get("reasoning")
		if not text or not isinstance(text, str):
			return []
		if self.blocks and isinstance(self.blocks[-1], ThinkingContent):
			self.blocks[-1].thinking += text
		else:
			self.blocks.append(ThinkingContent(thinking=text))
		return [ThinkingDelta(thinking=text)]

	def _add_text(self, delta: Mapping[str, Any]) -> list[AnyEvent]:
		text = delta.get("content")
		if not text or not isinstance(text, str):
			return []
		if self.blocks and isinstance(self.blocks[-1], TextContent):
			self.blocks[-1].text += text
		else:
			self.blocks.append(TextContent(text=text))
		return [TextDelta(text=text)]

	def _add_tool_calls(self, delta: Mapping[str, Any]) -> list[AnyEvent]:
		events: list[AnyEvent] = []
		for fragment in delta.get("tool_calls") or []:
			position = fragment.get("index") or 0
			if position not in self.partial_calls:
				self.partial_calls[position] = {"id": "", "name": "", "arguments": ""}
				self.blocks.append(position)
			parts = self.partial_calls[position]
			function = fragment.get("function") or {}
			parts["id"] = fragment.get("id") or parts["id"]
			parts["name"] = function.get("name") or parts["name"]
			# the provider splits the JSON at arbitrary points
			parts["arguments"] += function.get("arguments") or ""
			# announce only once both halves of the identity have arrived
			if position not in self.announced_calls and parts["id"] and parts["name"]:
				self.announced_calls.add(position)
				events.append(ToolCallStarted(id=parts["id"], name=parts["name"]))
		return events + self._ready_tool_calls()

	def _ready_tool_calls(self, *, allow_empty: bool = False) -> list[AnyEvent]:
		events: list[AnyEvent] = []
		for position, parts in sorted(self.partial_calls.items()):
			if position in self.ready_calls:
				continue
			ready = tool_call_display_ready_event(
				parts["id"],
				parts["name"],
				parts["arguments"],
				display_template=self.tool_display_templates.get(parts["name"]),
				complete=allow_empty,
			)
			if ready is not None:
				self.ready_calls.add(position)
				events.append(ready)
		return events

	def assistant_message(self, model: ChatCompletionsModel) -> AssistantMessage:
		content: list[TextContent | ThinkingContent | ToolCall] = []
		for block in self.blocks:
			if not isinstance(block, int):
				content.append(block)
				continue
			parts = self.partial_calls[block]
			if parts["id"] or parts["name"]:  # skip a call the provider never identified
				content.append(_build_tool_call(parts["id"], parts["name"], parts["arguments"]))
		has_tools = any(isinstance(block, ToolCall) for block in content)
		stop_reason = _stop_reason(self.finish_reason, has_tools=has_tools)
		message = AssistantMessage(
			content=content,
			api=model.api,
			provider=model.provider,
			model=model.model,
			response_model=self.response_model if self.response_model != model._model_id else None,
			response_id=self.response_id,
			stop_reason=stop_reason,
			error_message=f"The provider stopped the answer: {self.finish_reason}"
			if stop_reason == "error"
			else None,
		)
		return with_tool_call_displays(message, self.tool_display_templates)

	def usage(self, facts: ModelFacts | None) -> Usage:
		raw = self.raw_usage or {}
		details = raw.get("prompt_tokens_details") or {}
		usage = Usage(
			input_tokens=_integer(raw.get("prompt_tokens")),  # counts the cached tokens too
			output_tokens=_integer(raw.get("completion_tokens")),
			cache_read_tokens=_integer(details.get("cached_tokens")),
			cache_write_tokens=_integer(details.get("cache_write_tokens")),
		)
		if facts is not None:
			usage.cost = facts.cost(usage)
		return usage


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


def _stop_reason(value: str | None, *, has_tools: bool) -> StopReason:
	"""The provider's own signal first; tool calls only upgrade a plain stop. A truncated
	turn must stay "length" so the loop refuses its half-written calls."""
	if value in {"tool_calls", "tool_use"}:
		return "tool_use"
	if value in {"length", "max_tokens", "MAX_TOKENS", "incomplete"}:
		return "length"
	if value in {"abort", "aborted", "cancelled", "canceled"}:
		return "aborted"
	# the last one is DeepSeek's, for an answer it cut off under load
	if value in {"error", "content_filter", "network_error", "insufficient_system_resource"}:
		return "error"
	return "tool_use" if has_tools else "stop"


def _integer(value: Any) -> int:
	return value if isinstance(value, int) and not isinstance(value, bool) else 0


# --- transcript -> request messages ---------------------------------------

# labels the user turn that carries tool images, so the model knows where they came from
_TOOL_IMAGE_PREFACE = "Images returned by the tool calls above:"


def _openai_messages(request: ModelRequest, model: ChatCompletionsModel) -> list[dict[str, Any]]:
	out: list[dict[str, Any]] = [{"role": "system", "content": request.system_prompt}]
	dropped_calls: set[str] = set()
	# a tool message must directly follow its assistant call, so tool images wait and
	# go out as one user turn after the batch
	pending_images: list[ResolvedImage] = []
	supports_images = model.supports_images
	for message in request.messages:
		if not isinstance(message, ToolResult):
			_flush_tool_images(out, pending_images)
		if isinstance(message, UserMessage):
			text, images = resolve_user_content(
				message, resolve_attachment=request.resolve_attachment, supports_images=supports_images
			)
			content: str | list[dict[str, Any]] = text
			if images:
				content = [{"type": "text", "text": text}] if text else []
				content += [_image_part(image) for image in images]
			out.append({"role": "user", "content": content})
		elif isinstance(message, AssistantMessage):
			if message.stop_reason in {"error", "aborted"}:
				# drop this turn's results too: an answer without its call is rejected
				dropped_calls.update(call.id for call in message.tool_calls)
				continue
			assistant = _assistant_wire(message, model)
			if assistant["content"] or "tool_calls" in assistant:  # an empty turn is rejected
				out.append(assistant)
		elif isinstance(message, ToolResult):
			if message.tool_call_id in dropped_calls:
				continue
			out.append(
				{
					"role": "tool",
					"tool_call_id": message.tool_call_id,
					"content": tool_result_text(message, supports_images=supports_images),
				}
			)
			pending_images += resolve_tool_images(
				message, resolve_attachment=request.resolve_attachment, supports_images=supports_images
			)
	_flush_tool_images(out, pending_images)
	return out


def _flush_tool_images(out: list[dict[str, Any]], pending_images: list[ResolvedImage]) -> None:
	"""Send the images of the preceding tool results as one user message: a tool message
	cannot carry them."""
	if not pending_images:
		return
	content = [{"type": "text", "text": _TOOL_IMAGE_PREFACE}]
	content += [_image_part(image) for image in pending_images]
	out.append({"role": "user", "content": content})
	pending_images.clear()


def _image_part(image: ResolvedImage) -> dict[str, Any]:
	return {"type": "image_url", "image_url": {"url": image.data_url}}


def _assistant_wire(message: AssistantMessage, model: ChatCompletionsModel) -> dict[str, Any]:
	# a model reads its own thinking back as thinking; another model's as plain text
	same_model = message.provider == model.provider and message.model == model.model
	text_parts: list[str] = []
	reasoning_parts: list[str] = []
	for block in message.content:
		if isinstance(block, TextContent):
			text_parts.append(block.text)
		elif isinstance(block, ThinkingContent) and block.thinking and not block.redacted:
			if same_model:
				reasoning_parts.append(block.thinking)
			else:
				text_parts.append(block.thinking)
	assistant: dict[str, Any] = {"role": "assistant", "content": "".join(text_parts) or None}
	if message.tool_calls:
		assistant["tool_calls"] = [
			{
				"id": call.id,
				"type": "function",
				"function": {"name": call.name, "arguments": json.dumps(call.arguments)},
			}
			for call in message.tool_calls
		]
	if reasoning_parts:
		assistant["reasoning_content"] = "".join(reasoning_parts)
	return assistant
