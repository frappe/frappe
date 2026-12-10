"""OpenAI's chat completions API over plain HTTP: the request most providers accept.

`_openai_messages` writes the transcript as the request's messages, and `_ResponseAssembler` puts
one streamed answer back into ordered content blocks.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, get_args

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
from flow_harness.model.catalog import ModelFacts
from flow_harness.model.content import (
	TOOL_IMAGE_PREFACE,
	ResolvedImage,
	resolve_tool_images,
	resolve_user_content,
	tool_result_text,
)
from flow_harness.model.provider_apis.provider_api import ProviderApiModel, _build_tool_call, _integer
from flow_harness.model.tool_display import tool_call_display_ready_event, with_tool_call_displays

_EFFORT_LADDER: tuple[ReasoningEffort, ...] = ("minimal", "low", "medium", "high", "xhigh", "max")


class ChatCompletionsModel(ProviderApiModel):
	api = "chat_completions"
	path = "/chat/completions"

	def _payload(self, request: ModelRequest, params: dict[str, Any]) -> dict[str, Any]:
		if params.get("reasoning_effort") in get_args(ReasoningEffort):
			# any other value goes as written
			params = {**_thinking_params(params.pop("reasoning_effort"), self), **params}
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

	def _assembler(self, request: ModelRequest) -> _ResponseAssembler:
		return _ResponseAssembler(
			emit_deltas=request.stream, tool_display_templates=request.tool_display_templates
		)


def _thinking_params(effort: ReasoningEffort, model: ChatCompletionsModel) -> dict[str, Any]:
	"""A thinking level as `reasoning_effort`, at a level the model has. A model that is not in
	the bundled list gets the level as asked."""
	facts = model._facts
	efforts = facts.efforts if facts else []
	if effort == "off":
		if "none" in efforts:
			return {"reasoning_effort": "none"}
		if "deepseek" in model._model_id and facts is not None and facts.can_stop_thinking:
			return {"thinking": {"type": "disabled"}}  # DeepSeek's switch
		return {}
	if facts is None:
		return {"reasoning_effort": effort}
	level = _nearest_effort(effort, efforts)
	return {"reasoning_effort": level} if level else {}


def _nearest_effort(effort: ReasoningEffort, efforts: list[str]) -> str | None:
	"""The level, else the next one up, else the next one down (pi's rule)."""
	position = _EFFORT_LADDER.index(effort)
	for level in (*_EFFORT_LADDER[position:], *reversed(_EFFORT_LADDER[:position])):
		if level in efforts:
			return level
	return None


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

	def assistant_message(self, model: ProviderApiModel) -> AssistantMessage:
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


# --- transcript -> request messages ---------------------------------------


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
			# a later turn may use one of those ids again
			dropped_calls.difference_update(call.id for call in message.tool_calls)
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
	content = [{"type": "text", "text": TOOL_IMAGE_PREFACE}]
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
