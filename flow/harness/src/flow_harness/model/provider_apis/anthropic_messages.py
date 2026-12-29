"""Anthropic's messages API over plain HTTP.

`_anthropic_messages` writes the transcript as the request's messages, and `_ResponseAssembler`
puts one streamed answer back into ordered content blocks. A thinking block goes back to the
model that wrote it with its signature; another model reads it as plain text.
"""

from __future__ import annotations

import base64
import re
from collections.abc import AsyncIterator, Mapping
from dataclasses import dataclass, field
from typing import Any, get_args

import httpx

from flow_harness.events import (
	AnyEvent,
	AssistantMessage,
	ReasoningEffort,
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
from flow_harness.model.base import ModelRequest
from flow_harness.model.cancellation import aclose
from flow_harness.model.catalog import ModelFacts
from flow_harness.model.content import (
	TOOL_IMAGE_PREFACE,
	ResolvedImage,
	resolve_tool_images,
	resolve_user_content,
	tool_result_text,
)
from flow_harness.model.errors import ProviderError
from flow_harness.model.provider_apis.provider_api import ProviderApiModel, _build_tool_call, _integer
from flow_harness.model.tool_display import tool_call_display_ready_event, with_tool_call_displays

ANTHROPIC_VERSION = "2023-06-01"
# the output cap is required: this one is for a model the bundled list does not know
DEFAULT_MAX_TOKENS = 32_000
# pi's budgets for Anthropic's budget-based thinking. The map has no xhigh/max rungs:
# pi clamps both down to high on this path, and so does flow.
_ANTHROPIC_BUDGETS: dict[str, int] = {"minimal": 1024, "low": 2048, "medium": 8192, "high": 16384}
# opus-4-5, or the older 3-7-sonnet; a date is no version
_CLAUDE_VERSION = re.compile(
	r"(?:opus|sonnet|haiku|fable|mythos)-(?P<major>\d{1,2})(?:[.-](?P<minor>\d{1,2}))?(?!\d)"
	r"|claude-(?P<old_major>\d{1,2})(?:[.-](?P<old_minor>\d{1,2}))?-(?:opus|sonnet|haiku)",
	re.IGNORECASE,
)
# the smallest thinking budget
_MIN_THINKING_BUDGET = 1024
_CACHE_CONTROL = {"type": "ephemeral"}
# how Anthropic refuses a thinking block whose signature no longer fits the request
_REFUSED_THINKING = "Invalid `signature` in `thinking` block"
# a tool's schema may not be a choice between schemas at its root
_ROOT_CHOICES = {"anyOf", "oneOf", "allOf"}


class AnthropicMessagesModel(ProviderApiModel):
	api = "anthropic_messages"
	path = "/v1/messages"
	_thinking_refused = False

	def _payload(self, request: ModelRequest, params: dict[str, Any]) -> dict[str, Any]:
		# Anthropic's API has no `reasoning_effort`
		effort = params.pop("reasoning_effort", None)
		# thinking fields set in the params stand as they are
		if "thinking" not in params and "output_config" not in params:
			params = {**params, **_thinking_params(effort, self)}
		payload: dict[str, Any] = {
			"model": self._unprefixed_model_id,
			"max_tokens": self.max_output_tokens or DEFAULT_MAX_TOKENS,
			"messages": _anthropic_messages(request, self),
			**params,
			"stream": True,
		}
		if request.system_prompt:
			system = {"type": "text", "text": request.system_prompt, "cache_control": _CACHE_CONTROL}
			payload["system"] = [system]
		if request.tools:
			payload["tools"] = _anthropic_tools(request.tools)
		if request.max_output_tokens is not None:
			payload["max_tokens"] = request.max_output_tokens
		_fit_thinking_budget(payload)
		return payload

	def _request_headers(self) -> dict[str, str]:
		headers = {"anthropic-version": ANTHROPIC_VERSION, **self._headers}
		if self._api_key:
			headers["x-api-key"] = self._api_key
		return headers

	def _assembler(self, request: ModelRequest) -> _ResponseAssembler:
		return _ResponseAssembler(
			emit_deltas=request.stream, tool_display_templates=request.tool_display_templates
		)

	async def _response(
		self, request: ModelRequest, payload: dict[str, Any], client: httpx.AsyncClient, timeout: float
	) -> AsyncIterator[AnyEvent]:
		if self._thinking_refused:
			payload = _without_thinking(payload)
		attempt = super()._response(request, payload, client, timeout)
		try:
			async for event in attempt:
				yield event
		except ProviderError as error:
			if not self._thinking_refused and _REFUSED_THINKING in error.detail:
				# newer Claude models tie a thinking block to the system prompt, tools and messages
				# before it; when one of those has changed since, the retry goes without the blocks
				self._thinking_refused = True
				error.retryable = True
			raise
		finally:
			await aclose(attempt)


def _thinking_params(effort: Any, model: AnthropicMessagesModel) -> dict[str, Any]:
	"""A thinking level in Anthropic's fields: a token budget for an older Claude, an effort
	for a newer one."""
	if effort not in get_args(ReasoningEffort):
		return {}
	facts = model._facts
	efforts = facts.efforts if facts else []
	if effort == "off":
		# one on a token budget thinks only when asked to
		if (facts is not None and facts.can_stop_thinking) or _thinks_on_token_budget(model):
			return {"thinking": {"type": "disabled"}}
		# the newest models cannot stop thinking: they get the lowest level
		return {"output_config": {"effort": "low"}} if "low" in efforts else {}
	if _thinks_on_token_budget(model):
		budget = _ANTHROPIC_BUDGETS.get(effort, _ANTHROPIC_BUDGETS["high"])
		return {"thinking": {"type": "enabled", "budget_tokens": budget}}
	level = "low" if effort == "minimal" else effort
	if efforts and level not in efforts:
		# the nearest level it has
		level = "xhigh" if level == "max" and "xhigh" in efforts else "high"
	# without `display` the newest models hide their thinking
	return {"thinking": {"type": "adaptive", "display": "summarized"}, "output_config": {"effort": level}}


def _thinks_on_token_budget(model: AnthropicMessagesModel) -> bool:
	"""Claude 3.7 and 4.0 to 4.5 (opencode). A name without a Claude version goes by the
	bundled list: no "max" means a budget."""
	named = _CLAUDE_VERSION.search(model._unprefixed_model_id)
	if named is None:
		return model._facts is not None and "max" not in model._facts.efforts
	major = int(named["major"] or named["old_major"])
	minor = int(named["minor"] or named["old_minor"] or 0)
	return (major, minor) == (3, 7) or (major == 4 and minor < 6)


def _fit_thinking_budget(payload: dict[str, Any]) -> None:
	"""A thinking budget takes at most half of the output cap; below the smallest budget,
	no thinking."""
	thinking = payload.get("thinking")
	if not isinstance(thinking, dict) or "budget_tokens" not in thinking:
		return
	budget = min(thinking["budget_tokens"], payload["max_tokens"] // 2)
	if budget < _MIN_THINKING_BUDGET:
		del payload["thinking"]
	else:
		payload["thinking"] = {**thinking, "budget_tokens": budget}


def _without_thinking(payload: dict[str, Any]) -> dict[str, Any]:
	"""The same request with no thinking block in its history."""
	messages = []
	for message in payload["messages"]:
		content = [
			block for block in message["content"] if block["type"] not in {"thinking", "redacted_thinking"}
		]
		if content:
			messages.append({**message, "content": content})
	return {**payload, "messages": messages}


@dataclass(slots=True)
class _ResponseAssembler:
	"""Puts one streamed answer back into ordered content blocks.

	Anthropic opens each block under an index, fills it with deltas and closes it. `blocks`
	holds them by that index: a tool call as its id, name and the arguments so far.
	"""

	emit_deltas: bool
	tool_display_templates: Mapping[str, str]
	blocks: dict[int, TextContent | ThinkingContent | dict[str, str]] = field(default_factory=dict)
	ready_calls: set[int] = field(default_factory=set)
	raw_usage: dict[str, Any] = field(default_factory=dict)
	finish_reason: str | None = None
	refusal: str | None = None  # why the model refused, when it says
	response_id: str | None = None
	response_model: str | None = None

	def add_chunk(self, chunk: Mapping[str, Any]) -> list[AnyEvent]:
		"""Fold one event into the answer; return the live events it produced."""
		kind = chunk.get("type")
		events: list[AnyEvent] = []
		if kind == "message_start":
			message = chunk.get("message") or {}
			self.response_id = message.get("id")
			self.response_model = message.get("model")
			self._add_usage(message.get("usage"))
		elif kind == "content_block_start":
			events = self._start_block(chunk.get("index"), chunk.get("content_block") or {})
		elif kind == "content_block_delta":
			events = self._add_delta(chunk.get("index"), chunk.get("delta") or {})
		elif kind == "content_block_stop":
			events = self._ready_tool_call(chunk.get("index"), complete=True)
		elif kind == "message_delta":
			delta = chunk.get("delta") or {}
			self.finish_reason = delta.get("stop_reason") or self.finish_reason
			self.refusal = (delta.get("stop_details") or {}).get("explanation") or self.refusal
			self._add_usage(chunk.get("usage"))
		return events if self.emit_deltas else []

	def _add_usage(self, usage: Mapping[str, Any] | None) -> None:
		# the last event repeats the first one's counts or corrects them; a null is no count
		self.raw_usage.update({key: value for key, value in (usage or {}).items() if value is not None})

	def _start_block(self, index: Any, block: Mapping[str, Any]) -> list[AnyEvent]:
		kind = block.get("type")
		if kind == "text":
			self.blocks[index] = TextContent(text=block.get("text") or "")
		elif kind == "thinking":
			self.blocks[index] = ThinkingContent(
				thinking=block.get("thinking") or "", thinking_signature=block.get("signature") or None
			)
		elif kind == "redacted_thinking":
			self.blocks[index] = ThinkingContent(
				thinking="", thinking_signature=block.get("data"), redacted=True
			)
		elif kind == "tool_use":
			parts = {"id": block.get("id") or "", "name": block.get("name") or "", "arguments": ""}
			self.blocks[index] = parts
			return [ToolCallStarted(id=parts["id"], name=parts["name"])]
		return []

	def _add_delta(self, index: Any, delta: Mapping[str, Any]) -> list[AnyEvent]:
		block = self.blocks.get(index)
		kind = delta.get("type")
		if kind == "text_delta" and isinstance(block, TextContent):
			text = delta.get("text") or ""
			block.text += text
			return [TextDelta(text=text)] if text else []
		if kind == "thinking_delta" and isinstance(block, ThinkingContent):
			text = delta.get("thinking") or ""
			block.thinking += text
			return [ThinkingDelta(thinking=text)] if text else []
		if kind == "signature_delta" and isinstance(block, ThinkingContent):
			block.thinking_signature = (block.thinking_signature or "") + (delta.get("signature") or "")
		if kind == "input_json_delta" and isinstance(block, dict):
			# the provider splits the JSON at arbitrary points
			block["arguments"] += delta.get("partial_json") or ""
			return self._ready_tool_call(index)
		return []

	def _ready_tool_call(self, index: Any, *, complete: bool = False) -> list[AnyEvent]:
		parts = self.blocks.get(index)
		if not isinstance(parts, dict) or index in self.ready_calls:
			return []
		ready = tool_call_display_ready_event(
			parts["id"],
			parts["name"],
			parts["arguments"],
			display_template=self.tool_display_templates.get(parts["name"]),
			complete=complete,
		)
		if ready is None:
			return []
		self.ready_calls.add(index)
		return [ready]

	def assistant_message(self, model: ProviderApiModel) -> AssistantMessage:
		content: list[TextContent | ThinkingContent | ToolCall] = []
		for block in self.blocks.values():
			if isinstance(block, dict):
				content.append(_build_tool_call(block["id"], block["name"], block["arguments"]))
			elif isinstance(block, ThinkingContent) or block.text:  # an empty text block is left out
				content.append(block)
		has_tools = any(isinstance(block, ToolCall) for block in content)
		stop_reason = _stop_reason(self.finish_reason, has_tools=has_tools)
		message = AssistantMessage(
			content=content,
			api=model.api,
			provider=model.provider,
			model=model.model,
			response_model=self.response_model if self.response_model != model._unprefixed_model_id else None,
			response_id=self.response_id,
			stop_reason=stop_reason,
			error_message=f"The provider stopped the answer: {self.refusal or self.finish_reason}"
			if stop_reason == "error"
			else None,
		)
		return with_tool_call_displays(message, self.tool_display_templates)

	def usage(self, facts: ModelFacts | None) -> Usage:
		raw = self.raw_usage
		cache_read = _integer(raw.get("cache_read_input_tokens"))
		cache_write = _integer(raw.get("cache_creation_input_tokens"))
		usage = Usage(
			# Anthropic counts the cached tokens apart from the input; Flow's input holds them too
			input_tokens=_integer(raw.get("input_tokens")) + cache_read + cache_write,
			output_tokens=_integer(raw.get("output_tokens")),
			cache_read_tokens=cache_read,
			cache_write_tokens=cache_write,
		)
		if facts is not None:
			usage.cost = facts.cost(usage)
		return usage


def _stop_reason(value: str | None, *, has_tools: bool) -> StopReason:
	"""The provider's own signal first; tool calls only upgrade a plain stop. A truncated
	turn must stay "length" so the loop refuses its half-written calls."""
	if value == "tool_use":
		return "tool_use"
	if value in {"max_tokens", "model_context_window_exceeded"}:
		return "length"
	if value == "aborted":
		return "aborted"
	if value == "refusal":
		return "error"
	return "tool_use" if has_tools else "stop"


# --- transcript -> request messages ---------------------------------------


def _anthropic_messages(request: ModelRequest, model: AnthropicMessagesModel) -> list[dict[str, Any]]:
	out: list[dict[str, Any]] = []
	dropped_calls: set[str] = set()
	# every result of a turn's tool calls comes first in the user message that follows it,
	# so tool images wait and go in after the batch
	pending_images: list[ResolvedImage] = []
	supports_images = model.supports_images
	for message in request.messages:
		if not isinstance(message, ToolResult):
			_flush_tool_images(out, pending_images)
		if isinstance(message, UserMessage):
			text, images = resolve_user_content(
				message, resolve_attachment=request.resolve_attachment, supports_images=supports_images
			)
			content: list[dict[str, Any]] = [{"type": "text", "text": text}] if text.strip() else []
			content += [_image_part(image) for image in images]
			_add_user_content(out, content)
		elif isinstance(message, AssistantMessage):
			if message.stop_reason in {"error", "aborted"}:
				# drop this turn's results too: an answer without its call is rejected
				dropped_calls.update(call.id for call in message.tool_calls)
				continue
			# a later turn may use one of those ids again
			dropped_calls.difference_update(call.id for call in message.tool_calls)
			assistant = _assistant_wire(message, model)
			if assistant:  # an empty turn is rejected
				out.append({"role": "assistant", "content": assistant})
		elif isinstance(message, ToolResult):
			if message.tool_call_id in dropped_calls:
				continue
			result: dict[str, Any] = {
				"type": "tool_result",
				"tool_use_id": _tool_use_id(message.tool_call_id),
				"content": tool_result_text(message, supports_images=supports_images),
			}
			if message.is_error and result["content"]:  # an error needs its text
				result["is_error"] = True
			_add_user_content(out, [result])
			pending_images += resolve_tool_images(
				message, resolve_attachment=request.resolve_attachment, supports_images=supports_images
			)
	_flush_tool_images(out, pending_images)
	_mark_cache_breakpoint(out)
	return out


def _add_user_content(out: list[dict[str, Any]], content: list[dict[str, Any]]) -> None:
	"""What the user side says in a row is one message: Anthropic wants the results of one
	turn's tool calls together."""
	if not content:
		return
	if out and out[-1]["role"] == "user":
		out[-1]["content"] += content
	else:
		out.append({"role": "user", "content": content})


def _flush_tool_images(out: list[dict[str, Any]], pending_images: list[ResolvedImage]) -> None:
	"""Send the images of the preceding tool results after them, in the same user message."""
	if not pending_images:
		return
	content = [{"type": "text", "text": TOOL_IMAGE_PREFACE}]
	content += [_image_part(image) for image in pending_images]
	_add_user_content(out, content)
	pending_images.clear()


def _image_part(image: ResolvedImage) -> dict[str, Any]:
	data = base64.b64encode(image.data).decode("ascii")
	return {"type": "image", "source": {"type": "base64", "media_type": image.mime_type, "data": data}}


def _mark_cache_breakpoint(out: list[dict[str, Any]]) -> None:
	"""The prompt up to the last thing the user side said is read from the cache next time."""
	for message in reversed(out):
		if message["role"] == "user":
			message["content"][-1] = {**message["content"][-1], "cache_control": _CACHE_CONTROL}
			break


def _assistant_wire(message: AssistantMessage, model: AnthropicMessagesModel) -> list[dict[str, Any]]:
	# a model reads its own thinking back as thinking; another model's as plain text
	same_model = message.provider == model.provider and message.model == model.model
	content: list[dict[str, Any]] = []
	for block in message.content:
		if isinstance(block, TextContent):
			if block.text.strip():  # a blank text block is rejected
				content.append({"type": "text", "text": block.text})
		elif isinstance(block, ThinkingContent):
			if not same_model:
				if block.thinking.strip() and not block.redacted:
					content.append({"type": "text", "text": block.thinking})
				continue
			wire = _thinking_block_wire(block)
			if wire is not None:
				content.append(wire)
		else:
			content.append(
				{
					"type": "tool_use",
					"id": _tool_use_id(block.id),
					"name": block.name,
					"input": block.arguments,
				}
			)
	return content


def _thinking_block_wire(block: ThinkingContent) -> dict[str, Any] | None:
	"""Unsigned thinking cannot be verified upstream, so it is not sent back."""
	if block.redacted:
		if not block.thinking_signature:
			return None
		return {"type": "redacted_thinking", "data": block.thinking_signature}
	if not block.thinking_signature:
		return None
	return {
		"type": "thinking",
		"thinking": block.thinking,
		"signature": block.thinking_signature,
	}


def _tool_use_id(call_id: str) -> str:
	"""Anthropic takes letters, digits, `_` and `-` in an id; another model's may hold more."""
	return re.sub(r"[^a-zA-Z0-9_-]", "_", call_id)


def _anthropic_tools(tools: list[dict[str, Any]]) -> list[dict[str, Any]]:
	"""Flow's tools, which are written in OpenAI's shape, in Anthropic's; the last one marks
	where the cached prompt ends."""
	out = []
	for tool in tools:
		function = tool["function"]
		wire = {
			"name": function["name"],
			"input_schema": _input_schema(function.get("parameters")),
			# the arguments stream as they are written, not each one whole after a silence
			"eager_input_streaming": True,
		}
		if function.get("description"):
			wire["description"] = function["description"]
		out.append(wire)
	out[-1]["cache_control"] = _CACHE_CONTROL
	return out


def _input_schema(parameters: Mapping[str, Any] | None) -> dict[str, Any]:
	"""Anthropic wants an object at the root."""
	schema = {key: value for key, value in (parameters or {}).items() if key not in _ROOT_CHOICES}
	return {"properties": {}, **schema, "type": "object"}
