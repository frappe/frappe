"""OpenAI's Responses API over plain HTTP.

`_responses_input` writes the transcript as the request's input items, and `_ResponseAssembler`
puts one streamed answer back into ordered content blocks.

The API gives an answer three identities that Flow's neutral events do not model: the raw
reasoning item (encrypted), a message item's id and phase, and a function call's item id. All
three ride in `provider_state`: written when a response is assembled, read back by
`_responses_input` when the same model replays the turn, and invisible to every other layer.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator, Callable, Mapping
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
	TranscriptMessage,
	Usage,
	UserMessage,
)
from flow_harness.model.base import ModelRequest
from flow_harness.model.cancellation import aclose
from flow_harness.model.catalog import ModelFacts
from flow_harness.model.content import resolve_tool_images, resolve_user_content, tool_result_text
from flow_harness.model.errors import normalize_provider_error, provider_error_detail
from flow_harness.model.provider_apis.chat_completions import _EFFORT_LADDER, _nearest_effort
from flow_harness.model.provider_apis.provider_api import ProviderApiModel, _build_tool_call, _integer
from flow_harness.model.tool_display import tool_call_display_ready_event, with_tool_call_displays

# the API refuses a smaller output cap
_MIN_OUTPUT_TOKENS = 16
_FAILED = {"error", "response.failed"}
_FINISHED = {"response.completed", "response.done", "response.incomplete"}


class ResponsesModel(ProviderApiModel):
	api = "responses"
	path = "/responses"

	def _payload(self, request: ModelRequest, params: dict[str, Any]) -> dict[str, Any]:
		# the API has no `reasoning_effort`
		effort = params.pop("reasoning_effort", None)
		if "reasoning" not in params:  # one set in the params stands as it is
			params = {**_thinking_params(effort, self), **params}
		input_items = _responses_input(request.messages, self, resolve_attachment=request.resolve_attachment)
		if request.system_prompt:
			# first in the input: the newest models do not cache `instructions` (pi, opencode)
			input_items.insert(0, {"role": "developer", "content": request.system_prompt})
		payload: dict[str, Any] = {
			"model": self._unprefixed_model_id,
			"input": input_items,
			# the provider keeps nothing: each request carries the whole conversation
			"store": False,
			**params,
			"stream": True,
		}
		if request.tools:
			payload["tools"] = [_responses_tool(tool) for tool in request.tools]
		if request.max_output_tokens is not None:
			payload["max_output_tokens"] = max(request.max_output_tokens, _MIN_OUTPUT_TOKENS)
		if "reasoning" in payload or (self._facts is not None and self._facts.thinking):
			# a model that does not think refuses this
			payload.setdefault("include", ["reasoning.encrypted_content"])
		return payload

	def _request_headers(self) -> dict[str, str]:
		if not self._api_key:
			return self._headers
		return {**self._headers, "Authorization": f"Bearer {self._api_key}"}

	def _assembler(self, request: ModelRequest) -> _ResponseAssembler:
		return _ResponseAssembler(
			emit_deltas=request.stream, tool_display_templates=request.tool_display_templates
		)

	async def _chunks(self, response: httpx.Response) -> AsyncIterator[dict]:
		"""The stream's events up to the one that ends the answer; one that fails it is raised."""
		chunks = super()._chunks(response)
		try:
			async for chunk in chunks:
				kind = chunk.get("type")
				if kind in _FAILED:
					detail = provider_error_detail(chunk) or "The provider ended the stream with an error"
					raise normalize_provider_error(RuntimeError(detail), provider=self.provider)
				yield chunk
				if kind in _FINISHED:
					return
		finally:
			await aclose(chunks)


def _thinking_params(effort: Any, model: ResponsesModel) -> dict[str, Any]:
	"""The nearest level the model has; an unlisted model gets the level as asked. Without
	`summary` the thinking stays hidden."""
	if effort is None:
		return {}
	facts = model._facts
	efforts = facts.efforts if facts else []
	if effort == "off":
		# no off switch: the lowest level
		level = "none" if "none" in efforts else _nearest_effort("minimal", efforts)
		return {"reasoning": {"effort": level}} if level else {}
	if effort not in _EFFORT_LADDER:
		return {"reasoning": {"effort": effort}}  # any other value goes as written
	if facts is None or (facts.thinking is not None and not efforts):
		level = effort
	else:
		level = _nearest_effort(effort, efforts)
	return {"reasoning": {"effort": level, "summary": "auto"}} if level else {}


# --- response assembly -----------------------------------------------------


class _ToolCallBuilder:
	"""One function call's identity and its streamed argument fragments."""

	def __init__(self, item: Mapping[str, Any]):
		self.item_id = _string(item.get("id"))
		self.call_id = _string(item.get("call_id")) or "call_0"
		self.name = _string(item.get("name"))
		self.arguments = _string(item.get("arguments"))

	def build(self) -> ToolCall:
		call = _build_tool_call(self.call_id, self.name, self.arguments)
		call.provider_state = {"item_id": self.item_id} if self.item_id else None
		return call


@dataclass(slots=True)
class _ResponseAssembler:
	"""Assembles one Responses SSE stream into ordered content blocks.

	Blocks are keyed by the item id events reference them with; a tool call sits in
	`content` as its builder until the final assembly parses its arguments once.
	"""

	emit_deltas: bool
	tool_display_templates: Mapping[str, str] = field(default_factory=dict)
	content: list[TextContent | ThinkingContent | _ToolCallBuilder] = field(default_factory=list)
	positions: dict[str, int] = field(default_factory=dict)
	calls: dict[str, _ToolCallBuilder] = field(default_factory=dict)  # by item id and call id
	ready_calls: set[str] = field(default_factory=set)
	reasoning_part_keys: dict[str, tuple[str, int]] = field(default_factory=dict)
	raw_usage: Mapping[str, Any] | None = None
	finish_reason: str | None = None
	incomplete_reason: str | None = None  # why the provider cut the answer short, when it says
	response_id: str | None = None
	response_model: str | None = None

	def add_chunk(self, chunk: Mapping[str, Any]) -> list[AnyEvent]:
		"""Fold one SSE event into the assembly; return the live deltas it produced."""
		kind = chunk.get("type")
		item = chunk.get("item")
		if kind == "response.output_item.added" and isinstance(item, Mapping):
			return self._open_item(item)
		if kind == "response.function_call_arguments.delta":
			call = _find_call(self.calls, chunk.get("item_id"), chunk.get("call_id"))
			if call is not None and isinstance(chunk.get("delta"), str):
				call.arguments += chunk["delta"]
				return self._ready_event(call)
		elif kind == "response.function_call_arguments.done":
			call = _find_call(self.calls, chunk.get("item_id"), chunk.get("call_id"))
			if call is not None and isinstance(chunk.get("arguments"), str):
				call.arguments = chunk["arguments"]
				return self._ready_event(call, allow_empty=True)
		elif kind in {"response.reasoning_summary_text.delta", "response.reasoning_text.delta"}:
			return self._append_thinking(chunk)
		elif kind in {"response.output_text.delta", "response.refusal.delta"}:
			return self._append_text(chunk)
		elif kind in {"response.output_item.done", "response.output_item.completed"}:
			if isinstance(item, Mapping):
				return self._close_item(item)
		elif kind in _FINISHED:
			self._finish(chunk, truncated=kind == "response.incomplete")
			return self._ready_events(allow_empty=True)
		return []

	def _open_item(self, item: Mapping[str, Any]) -> list[AnyEvent]:
		item_type = item.get("type")
		if item_type == "reasoning":
			self._place(
				_string(item.get("id")),
				ThinkingContent(thinking=_reasoning_text(item), provider_state={"item": dict(item)}),
			)
		elif item_type == "message":
			self._place(
				_string(item.get("id")),
				TextContent(text=_message_text(item), provider_state=_message_state(item)),
			)
		elif item_type == "function_call":
			call = _ToolCallBuilder(item)
			self._register(call)
			self.content.append(call)
			events: list[AnyEvent] = []
			if self.emit_deltas:
				events.append(ToolCallStarted(id=call.call_id, name=call.name))
			events.extend(self._ready_event(call))
			return events
		return []

	def _close_item(self, item: Mapping[str, Any]) -> list[AnyEvent]:
		item_type = item.get("type")
		if item_type == "reasoning":
			item_id = _string(item.get("id"))
			streamed = self._block_at(item_id, ThinkingContent)
			sealed = ThinkingContent(
				# the done item omits summary text when it was only streamed
				thinking=_reasoning_text(item) or (streamed.thinking if streamed else ""),
				provider_state={"item": dict(item)},
			)
			if streamed is None:
				self._place(item_id, sealed)
			else:
				self.content[self.positions[item_id]] = sealed
		elif item_type == "function_call":
			call = _find_call(self.calls, item.get("id"), item.get("call_id"))
			if call is None:
				call = _ToolCallBuilder(item)
				self._register(call)
				self.content.append(call)
			if isinstance(item.get("arguments"), str):
				call.arguments = item["arguments"]
			return self._ready_event(call, allow_empty=True)
		elif item_type == "message":
			return self._close_message(item)
		return []

	def _ready_event(self, call: _ToolCallBuilder, *, allow_empty: bool = False) -> list[AnyEvent]:
		if not self.emit_deltas or call.call_id in self.ready_calls:
			return []
		event = tool_call_display_ready_event(
			call.call_id,
			call.name,
			call.arguments,
			display_template=self.tool_display_templates.get(call.name),
			complete=allow_empty,
		)
		if event is None:
			return []
		self.ready_calls.add(call.call_id)
		return [event]

	def _ready_events(self, *, allow_empty: bool = False) -> list[AnyEvent]:
		events: list[AnyEvent] = []
		for block in self.content:
			if isinstance(block, _ToolCallBuilder):
				events.extend(self._ready_event(block, allow_empty=allow_empty))
		return events

	def _close_message(self, item: Mapping[str, Any]) -> list[AnyEvent]:
		item_id = _string(item.get("id"))
		text = _message_text(item)
		block = self._block_at(item_id, TextContent)
		if block is None:
			if text:
				self._place(item_id, TextContent(text=text, provider_state=_message_state(item)))
			return []
		block.provider_state = _message_state(item) or block.provider_state
		if text and not block.text:
			block.text = text
			if self.emit_deltas:
				return [TextDelta(text=text)]
		return []

	def _append_thinking(self, raw: Mapping[str, Any]) -> list[AnyEvent]:
		delta = raw.get("delta")
		if not isinstance(delta, str) or not delta:
			return []
		item_id = _string(raw.get("item_id"))
		block = self._block_at(item_id, ThinkingContent)
		if block is None:
			block = ThinkingContent(thinking="")
			self._place(item_id, block)
		part_key = _reasoning_part_key(raw)
		previous = self.reasoning_part_keys.get(item_id)
		separator = (
			"\n\n"
			if part_key is not None and previous is not None and part_key != previous and block.thinking
			else ""
		)
		if part_key is not None:
			self.reasoning_part_keys[item_id] = part_key
		text = separator + delta
		block.thinking += text
		return [ThinkingDelta(thinking=text)] if self.emit_deltas else []

	def _append_text(self, raw: Mapping[str, Any]) -> list[AnyEvent]:
		delta = raw.get("delta")
		if not isinstance(delta, str) or not delta:
			return []
		item_id = _string(raw.get("item_id"))
		block = self._block_at(item_id, TextContent)
		if block is None:
			block = TextContent(text="", provider_state={"id": item_id} if item_id else None)
			self._place(item_id, block)
		block.text += delta
		return [TextDelta(text=delta)] if self.emit_deltas else []

	def _finish(self, raw: Mapping[str, Any], *, truncated: bool) -> None:
		response = raw.get("response")
		if isinstance(response, Mapping):
			usage = response.get("usage")
			self.raw_usage = usage if isinstance(usage, Mapping) else None
			self.response_id = _string(response.get("id")) or None
			self.response_model = _string(response.get("model")) or None
			details = response.get("incomplete_details")
			if isinstance(details, Mapping):
				self.incomplete_reason = _string(details.get("reason")) or None
			self._fill_encrypted_reasoning(response.get("output"))
		if not truncated:
			self.finish_reason = "stop"
		elif self.incomplete_reason in {None, "max_output_tokens"}:
			self.finish_reason = "length"
		else:
			self.finish_reason = "error"  # the content filter

	def _fill_encrypted_reasoning(self, output: Any) -> None:
		"""Azure may leave a reasoning item's encrypted content out of its done event and send
		it in the finished response alone (pi). Without it the item cannot go back."""
		for item in output if isinstance(output, list) else ():
			if not isinstance(item, Mapping) or not item.get("encrypted_content"):
				continue
			block = self._block_at(_string(item.get("id")), ThinkingContent)
			stored = block.provider_state.get("item") if block and block.provider_state else None
			if isinstance(stored, dict) and not stored.get("encrypted_content"):
				stored["encrypted_content"] = item["encrypted_content"]

	def assistant_message(self, model: ProviderApiModel) -> AssistantMessage:
		content = [block.build() if isinstance(block, _ToolCallBuilder) else block for block in self.content]
		has_calls = any(isinstance(block, ToolCall) for block in content)
		actual = self.response_model
		stop_reason = _stop_reason(self.finish_reason, has_tools=has_calls)
		message = AssistantMessage(
			content=content,
			api=model.api,
			provider=model.provider,
			model=model.model,
			response_model=actual if actual and actual != model._unprefixed_model_id else None,
			response_id=self.response_id,
			stop_reason=stop_reason,
			error_message=f"The provider stopped the answer: {self.incomplete_reason}"
			if stop_reason == "error"
			else None,
		)
		return with_tool_call_displays(message, self.tool_display_templates)

	def usage(self, facts: ModelFacts | None) -> Usage:
		raw = self.raw_usage or {}
		details = raw.get("input_tokens_details")
		details = details if isinstance(details, Mapping) else {}
		usage = Usage(
			input_tokens=_integer(raw.get("input_tokens")),  # counts the cached tokens too
			output_tokens=_integer(raw.get("output_tokens")),
			cache_read_tokens=_integer(details.get("cached_tokens")),
			cache_write_tokens=_integer(details.get("cache_write_tokens")),
		)
		if facts is not None:
			usage.cost = facts.cost(usage)
		return usage

	def _place(self, item_id: str, block: TextContent | ThinkingContent) -> None:
		self.positions[item_id] = len(self.content)
		self.content.append(block)

	def _register(self, call: _ToolCallBuilder) -> None:
		for key in (call.item_id, call.call_id):
			if key:
				self.calls[key] = call

	def _block_at[B: (TextContent, ThinkingContent)](self, item_id: str, block_type: type[B]) -> B | None:
		position = self.positions.get(item_id)
		if position is None:
			return None
		block = self.content[position]
		return block if isinstance(block, block_type) else None


def _find_call(calls: dict[str, _ToolCallBuilder], *candidates: Any) -> _ToolCallBuilder | None:
	"""Match a call by any id the event carries; a lone call needs no id at all."""
	for value in candidates:
		if isinstance(value, str) and value in calls:
			return calls[value]
	unique = {id(call): call for call in calls.values()}
	return next(iter(unique.values())) if len(unique) == 1 else None


def _stop_reason(value: str | None, *, has_tools: bool) -> StopReason:
	"""Tool calls only upgrade a plain stop: an incomplete response keeps "length" so its
	possibly-truncated calls are never executed."""
	if value == "length":
		return "length"
	if value == "aborted":
		return "aborted"
	if value == "error":
		return "error"
	return "tool_use" if has_tools else "stop"


# --- transcript -> Responses input ----------------------------------------


def _responses_input(
	messages: list[TranscriptMessage],
	model: ProviderApiModel,
	*,
	resolve_attachment: Callable[[str], bytes] | None = None,
) -> list[dict]:
	items: list[dict] = []
	text_index = 0
	dropped_calls: set[str] = set()
	supports_images = model.supports_images
	for message in messages:
		if isinstance(message, UserMessage):
			text, images = resolve_user_content(
				message,
				resolve_attachment=resolve_attachment,
				supports_images=supports_images,
			)
			content = []
			if text:
				content.append({"type": "input_text", "text": text})
			content.extend({"type": "input_image", "image_url": image.data_url} for image in images)
			items.append({"role": "user", "content": content})
		elif isinstance(message, AssistantMessage):
			if message.stop_reason in {"error", "aborted"}:
				# drop this turn's results too: an answer without its call is rejected
				dropped_calls.update(call.id for call in message.tool_calls)
				continue
			# a later turn may use one of those ids again
			dropped_calls.difference_update(call.id for call in message.tool_calls)
			same_model = (
				message.api == model.api
				and message.provider == model.provider
				and message.model == model.model
			)
			# the API ties a turn's item ids to its reasoning items: all of them go back, or none
			replays = same_model and all(
				_stored_reasoning_item(block) is not None
				for block in message.content
				if isinstance(block, ThinkingContent)
			)
			for block in message.content:
				if isinstance(block, ThinkingContent):
					reasoning_item = _stored_reasoning_item(block) if replays else None
					if reasoning_item is not None:
						items.append(reasoning_item)
					elif not same_model and not block.redacted and block.thinking:
						# deliberately degrades cross-model thinking to ordinary text; the model's own
						# would read to it as words it said
						items.append(_assistant_text_item(block.thinking, f"msg_{text_index}"))
						text_index += 1
				elif isinstance(block, TextContent):
					item_id, phase = _message_identity(block.provider_state) if replays else (None, None)
					items.append(_assistant_text_item(block.text, item_id or f"msg_{text_index}", phase))
					text_index += 1
				elif isinstance(block, ToolCall):
					items.append(_function_call_item(block, with_item_id=replays))
		elif isinstance(message, ToolResult):
			if message.tool_call_id in dropped_calls:
				continue
			images = resolve_tool_images(
				message, resolve_attachment=resolve_attachment, supports_images=supports_images
			)
			output: str | list[dict] = tool_result_text(message, supports_images=supports_images)
			if images:
				# the Responses API takes image parts inside the tool output itself
				output = [
					{"type": "input_text", "text": message.content},
					*({"type": "input_image", "image_url": image.data_url} for image in images),
				]
			items.append(
				{
					"type": "function_call_output",
					"call_id": message.tool_call_id,
					"output": output,
				}
			)
	return items


def _stored_reasoning_item(block: ThinkingContent) -> dict | None:
	"""The raw reasoning item this block was streamed as. The API reads one back from its
	encrypted content alone, as it stores nothing."""
	state = block.provider_state
	item = state.get("item") if isinstance(state, dict) else None
	return item if isinstance(item, dict) and item.get("encrypted_content") else None


def _message_identity(state: dict | None) -> tuple[str | None, str | None]:
	"""The (item id, phase) a text block was streamed with, if we stored them."""
	if not isinstance(state, dict):
		return None, None
	item_id = state.get("id")
	if not isinstance(item_id, str) or not item_id:
		return None, None
	phase = state.get("phase")
	return item_id, phase if isinstance(phase, str) else None


def _assistant_text_item(text: str, item_id: str, phase: str | None = None) -> dict:
	item = {
		"type": "message",
		"role": "assistant",
		"content": [{"type": "output_text", "text": text, "annotations": []}],
		"status": "completed",
		"id": item_id,
	}
	if phase is not None:
		item["phase"] = phase
	return item


def _function_call_item(call: ToolCall, *, with_item_id: bool) -> dict:
	item = {
		"type": "function_call",
		"call_id": call.id,
		"name": call.name,
		"arguments": json.dumps(call.arguments),
		# as returned: the newest models need it to keep thinking after a call
		"status": "completed",
	}
	state = call.provider_state
	item_id = state.get("item_id") if isinstance(state, dict) else None
	if with_item_id and isinstance(item_id, str) and item_id:
		item["id"] = item_id
	return item


def _responses_tool(tool: dict[str, Any]) -> dict:
	function = tool.get("function") or {}
	return {
		"type": "function",
		"name": function.get("name") or "",
		"description": function.get("description") or "",
		"parameters": function.get("parameters") or {},
		# left out, the API rewrites the schema as a strict one
		"strict": False,
	}


# --- wire readers ----------------------------------------------------------


def _message_state(item: Mapping[str, Any]) -> dict | None:
	"""The identity a message must replay with: its item id, plus the phase the API
	attaches to commentary vs final answers."""
	item_id = _string(item.get("id"))
	if not item_id:
		return None
	phase = item.get("phase")
	if isinstance(phase, str) and phase in {"commentary", "final_answer"}:
		return {"id": item_id, "phase": phase}
	return {"id": item_id}


def _reasoning_text(item: Mapping[str, Any]) -> str:
	"""Summary text when the model summarises, else the raw reasoning text."""
	for key in ("summary", "content"):
		parts = item.get(key)
		if not isinstance(parts, list):
			continue
		text = "\n\n".join(
			part.get("text", "")
			for part in parts
			if isinstance(part, Mapping) and isinstance(part.get("text"), str) and part.get("text")
		)
		if text:
			return text
	return ""


def _reasoning_part_key(raw: Mapping[str, Any]) -> tuple[str, int] | None:
	"""Identity of one streamed reasoning part, when the provider supplies it."""
	kind = raw.get("type")
	index_field = "summary_index" if kind == "response.reasoning_summary_text.delta" else "content_index"
	index = raw.get(index_field)
	return (index_field, index) if isinstance(index, int) and not isinstance(index, bool) else None


def _message_text(item: Mapping[str, Any]) -> str:
	"""What the message says: its text, or the words of a refusal."""
	parts = item.get("content")
	if not isinstance(parts, list):
		return ""
	return "".join(
		_string(part.get("text") if part.get("type") == "output_text" else part.get("refusal"))
		for part in parts
		if isinstance(part, Mapping) and part.get("type") in {"output_text", "refusal"}
	)


def _string(value: Any) -> str:
	return value if isinstance(value, str) else ""
