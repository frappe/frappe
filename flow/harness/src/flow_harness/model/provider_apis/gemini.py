"""Gemini's generateContent API over plain HTTP.

`_gemini_messages` writes the transcript as the request's contents, and `_ResponseAssembler`
puts one streamed answer back into ordered content blocks.

Gemini signs parts of an answer. A signature goes back on the part it came with, to the model
that wrote it: in a thinking block's `thinking_signature`, else in `provider_state`.
"""

from __future__ import annotations

import base64
import re
import uuid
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
from flow_harness.model.errors import ProviderError, provider_error_from_http
from flow_harness.model.provider_apis.chat_completions import _nearest_effort
from flow_harness.model.provider_apis.provider_api import ProviderApiModel, _integer
from flow_harness.model.tool_display import tool_call_display_ready_event, with_tool_call_displays

# params that are fields of the request itself; any other one is a field of `generationConfig`
_BODY_FIELDS = ("generationConfig", "safetySettings", "toolConfig", "cachedContent", "serviceTier")
# pi's budgets for a model that takes a token budget; a higher level gets the model's largest
_BUDGETS = {"minimal": 128, "low": 2048, "medium": 8192}
_LARGEST_BUDGET = 24576
# Gemini 1 and 2 take no call ids, and no images inside a tool's result
_OLD_GEMINI = re.compile(r"gemini(?:-live)?-[12](?:\D|$)")
# what Google documents for a call that has lost its signature, or never had one
_NO_SIGNATURE = "skip_thought_signature_validator"
# the model wrote something it should not have: the same request often works the next time
_RETRIED = {"MALFORMED_FUNCTION_CALL", "MALFORMED_RESPONSE", "UNEXPECTED_TOOL_CALL"}


class GeminiModel(ProviderApiModel):
	api = "gemini"

	@property
	def path(self) -> str:
		return f"/models/{self._model_id}:streamGenerateContent?alt=sse"

	def _payload(self, request: ModelRequest, params: dict[str, Any]) -> dict[str, Any]:
		# Gemini's API has no `reasoning_effort`
		effort = params.pop("reasoning_effort", None)
		body = {key: params.pop(key) for key in _BODY_FIELDS if key in params}
		config: dict[str, Any] = {**params, **(body.pop("generationConfig", None) or {})}
		if request.max_output_tokens is not None:
			config["maxOutputTokens"] = request.max_output_tokens
		if "thinkingConfig" not in config:  # one set in the params stands as it is
			thinking = _thinking_config(effort, self, request.max_output_tokens)
			if thinking:
				config["thinkingConfig"] = thinking
		payload: dict[str, Any] = {"contents": _gemini_messages(request, self), **body}
		if request.system_prompt:
			payload["systemInstruction"] = {"parts": [{"text": request.system_prompt}]}
		if request.tools:
			payload["tools"] = [{"functionDeclarations": [_gemini_tool(tool) for tool in request.tools]}]
		if config:
			payload["generationConfig"] = config
		return payload

	def _request_headers(self) -> dict[str, str]:
		if not self._api_key:
			return self._headers
		return {**self._headers, "x-goog-api-key": self._api_key}

	def _assembler(self, request: ModelRequest) -> _ResponseAssembler:
		return _ResponseAssembler(
			emit_deltas=request.stream,
			tool_display_templates=request.tool_display_templates,
			provider=self.provider,
		)

	async def _chunks(self, response: httpx.Response) -> AsyncIterator[dict]:
		"""The stream's chunks; an error in it is raised by its HTTP code, which says whether
		to try again."""
		chunks = super()._chunks(response)
		try:
			async for chunk in chunks:
				error = chunk.get("error")
				if isinstance(error, Mapping) and isinstance(error.get("code"), int):
					raise provider_error_from_http(
						status_code=error["code"], provider=self.provider, body=chunk
					)
				yield chunk
		finally:
			await aclose(chunks)


def _thinking_config(effort: Any, model: GeminiModel, output_cap: int | None) -> dict[str, Any]:
	"""A thinking level in Gemini's fields: a level for a model that has levels, a token budget
	for an older one. Without `includeThoughts` the thinking stays hidden."""
	if effort not in get_args(ReasoningEffort):
		effort = None
	facts = model._facts
	if facts is None:
		if effort in {None, "off"} or _is_old(model):
			return {}
		# not in the bundled list: taken for a newer Gemini, and each of those has these levels
		level = {"minimal": "low", "xhigh": "high", "max": "high"}.get(effort, effort)
		return {"includeThoughts": True, "thinkingLevel": level}
	if not facts.thinking:
		return {}
	if effort is None:
		return {"includeThoughts": True}
	efforts = facts.efforts
	budget = next((option for option in facts.thinking if option.get("type") == "budget_tokens"), None)
	smallest = budget.get("min", 0) if budget else 0
	if effort == "off":
		if efforts:
			# a model with levels cannot stop thinking: it gets its lowest one
			return {"thinkingLevel": _nearest_effort("minimal", efforts)}
		return {"thinkingBudget": 0 if facts.can_stop_thinking else smallest}
	if efforts:
		return {"includeThoughts": True, "thinkingLevel": _nearest_effort(effort, efforts)}
	if budget is None:
		return {"includeThoughts": True, "thinkingBudget": -1}  # the model decides how much
	largest = budget.get("max", _LARGEST_BUDGET)
	tokens = min(_BUDGETS.get(effort, largest), largest)
	if output_cap is not None:
		# the thinking counts against the output cap: it takes at most half of it
		tokens = min(tokens, output_cap // 2)
	return {"includeThoughts": True, "thinkingBudget": max(tokens, smallest)}


def _gemini_tool(tool: dict[str, Any]) -> dict[str, Any]:
	function = tool.get("function") or {}
	return {
		"name": function.get("name") or "",
		"description": function.get("description") or "",
		# this field takes JSON Schema as it is; `parameters` takes only a subset of it
		"parametersJsonSchema": function.get("parameters") or {"type": "object"},
	}


@dataclass(slots=True)
class _ResponseAssembler:
	"""Puts one streamed answer back into ordered content blocks.

	Each chunk holds the next parts of the answer. Text continues the block before it when
	that is of its kind; a tool call arrives whole.
	"""

	emit_deltas: bool
	tool_display_templates: Mapping[str, str]
	provider: str
	content: list[TextContent | ThinkingContent | ToolCall] = field(default_factory=list)
	open_block: TextContent | ThinkingContent | None = None  # what the text that comes next continues
	raw_usage: Mapping[str, Any] = field(default_factory=dict)
	finish_reason: str | None = None
	response_id: str | None = None
	response_model: str | None = None

	def add_chunk(self, chunk: Mapping[str, Any]) -> list[AnyEvent]:
		"""Fold one chunk into the answer; return the live events it produced."""
		self.response_id = self.response_id or chunk.get("responseId")
		self.response_model = chunk.get("modelVersion") or self.response_model
		if isinstance(chunk.get("usageMetadata"), Mapping):
			self.raw_usage = chunk["usageMetadata"]  # each count is the answer's total so far
		candidate = next(iter(chunk.get("candidates") or []), None) or {}
		events: list[AnyEvent] = []
		for part in (candidate.get("content") or {}).get("parts") or []:
			events += self._add_part(part)
		reason = candidate.get("finishReason")
		if reason in _RETRIED:
			raise ProviderError(
				kind="transport",
				retryable=True,
				status_code=None,
				provider=self.provider,
				detail=f"The provider stopped the answer: {reason}",
			)
		if reason and reason != "FINISH_REASON_UNSPECIFIED":
			self.finish_reason = reason
		blocked = (chunk.get("promptFeedback") or {}).get("blockReason")
		if blocked and self.finish_reason is None:
			# a refused prompt gets no answer, and so no finish reason
			self.finish_reason = f"prompt blocked ({blocked})"
		return events if self.emit_deltas else []

	def _add_part(self, part: Mapping[str, Any]) -> list[AnyEvent]:
		signature = part.get("thoughtSignature") or None
		call = part.get("functionCall")
		if isinstance(call, Mapping):
			self.open_block = None
			return self._add_call(call, signature)
		text = part.get("text")
		if not isinstance(text, str):
			return []
		thinks = part.get("thought") is True
		block = self.open_block
		if block is None or isinstance(block, ThinkingContent) != thinks:
			block = ThinkingContent(thinking="") if thinks else TextContent(text="")
			self.content.append(block)
			self.open_block = block
		# a block's signature may come on its last part, with no text
		if isinstance(block, ThinkingContent):
			block.thinking += text
			block.thinking_signature = signature or block.thinking_signature
			return [ThinkingDelta(thinking=text)] if text else []
		block.text += text
		if signature:
			block.provider_state = {"thought_signature": signature}
		return [TextDelta(text=text)] if text else []

	def _add_call(self, call: Mapping[str, Any], signature: str | None) -> list[AnyEvent]:
		call_id = call.get("id")
		taken = {block.id for block in self.content if isinstance(block, ToolCall)}
		if not isinstance(call_id, str) or not call_id or call_id in taken:
			call_id = f"call_{uuid.uuid4().hex}"  # an older Gemini gives no id
		name = call.get("name") or ""
		arguments = call.get("args")
		tool_call = ToolCall(
			id=call_id,
			name=name,
			arguments=arguments if isinstance(arguments, dict) else {},
			provider_state={"thought_signature": signature} if signature else None,
		)
		self.content.append(tool_call)
		events: list[AnyEvent] = [ToolCallStarted(id=call_id, name=name)]
		ready = tool_call_display_ready_event(
			call_id, name, tool_call.arguments, display_template=self.tool_display_templates.get(name)
		)
		if ready is not None:
			events.append(ready)
		return events

	def assistant_message(self, model: ProviderApiModel) -> AssistantMessage:
		# a block with no text is kept only for its signature
		content = [block for block in self.content if isinstance(block, ToolCall) or _part(block) is not None]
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
		raw = self.raw_usage
		usage = Usage(
			input_tokens=_integer(raw.get("promptTokenCount")),  # counts the cached tokens too
			# Gemini counts the thinking apart from the answer
			output_tokens=_integer(raw.get("candidatesTokenCount")) + _integer(raw.get("thoughtsTokenCount")),
			cache_read_tokens=_integer(raw.get("cachedContentTokenCount")),
		)
		if facts is not None:
			usage.cost = facts.cost(usage)
		return usage


def _stop_reason(value: str | None, *, has_tools: bool) -> StopReason:
	"""Tool calls only upgrade a plain stop: a truncated turn stays "length" so the loop
	refuses its calls. Any other reason is a refusal or a fault."""
	if value == "STOP":
		return "tool_use" if has_tools else "stop"
	if value in {"MAX_TOKENS", "CONTINUATION"}:
		return "length"
	if value == "aborted":
		return "aborted"
	return "error"


# --- transcript -> request contents ---------------------------------------


def _gemini_messages(request: ModelRequest, model: GeminiModel) -> list[dict[str, Any]]:
	out: list[dict[str, Any]] = []
	dropped_calls: set[str] = set()
	# every result of a turn's tool calls goes in one user turn, so the images an older Gemini
	# cannot take inside a result wait and go in after the batch
	pending_images: list[ResolvedImage] = []
	supports_images = model.supports_images
	old = _is_old(model)
	for message in request.messages:
		if not isinstance(message, ToolResult):
			_flush_tool_images(out, pending_images)
		if isinstance(message, UserMessage):
			text, images = resolve_user_content(
				message, resolve_attachment=request.resolve_attachment, supports_images=supports_images
			)
			parts: list[dict[str, Any]] = [{"text": text}] if text.strip() else []
			parts += [_image_part(image) for image in images]
			if parts:  # an empty turn is rejected
				out.append({"role": "user", "parts": parts})
		elif isinstance(message, AssistantMessage):
			if message.stop_reason in {"error", "aborted"}:
				# drop this turn's results too: an answer without its call is rejected
				dropped_calls.update(call.id for call in message.tool_calls)
				continue
			# a later turn may use one of those ids again
			dropped_calls.difference_update(call.id for call in message.tool_calls)
			parts = _model_parts(message, model, with_ids=not old)
			if parts:
				out.append({"role": "model", "parts": parts})
		elif isinstance(message, ToolResult):
			if message.tool_call_id in dropped_calls:
				continue
			text = tool_result_text(message, supports_images=supports_images)
			response: dict[str, Any] = {
				"name": message.name,
				"response": {"error" if message.is_error else "output": text},
			}
			if not old:
				response["id"] = _call_id(message.tool_call_id)
			images = resolve_tool_images(
				message, resolve_attachment=request.resolve_attachment, supports_images=supports_images
			)
			if old:
				pending_images += images
			elif images:
				response["parts"] = [_image_part(image) for image in images]
			_add_function_response(out, {"functionResponse": response})
	_flush_tool_images(out, pending_images)
	return out


def _is_old(model: GeminiModel) -> bool:
	return _OLD_GEMINI.search(model._model_id.lower()) is not None


def _add_function_response(out: list[dict[str, Any]], part: dict[str, Any]) -> None:
	"""The results of one turn's tool calls are one user turn."""
	if out and out[-1]["role"] == "user" and "functionResponse" in out[-1]["parts"][0]:
		out[-1]["parts"].append(part)
	else:
		out.append({"role": "user", "parts": [part]})


def _flush_tool_images(out: list[dict[str, Any]], pending_images: list[ResolvedImage]) -> None:
	"""Send the images of the preceding tool results after them, in a user turn of their own."""
	if not pending_images:
		return
	parts: list[dict[str, Any]] = [{"text": TOOL_IMAGE_PREFACE}]
	parts += [_image_part(image) for image in pending_images]
	out.append({"role": "user", "parts": parts})
	pending_images.clear()


def _image_part(image: ResolvedImage) -> dict[str, Any]:
	data = base64.b64encode(image.data).decode("ascii")
	return {"inlineData": {"mimeType": image.mime_type, "data": data}}


def _model_parts(message: AssistantMessage, model: GeminiModel, *, with_ids: bool) -> list[dict[str, Any]]:
	# a model reads its own thinking and signatures back; another model's thinking is plain text
	same_model = (
		message.api == model.api and message.provider == model.provider and message.model == model.model
	)
	parts: list[dict[str, Any]] = []
	signed_call = False
	for block in message.content:
		if isinstance(block, ToolCall):
			call: dict[str, Any] = {"name": block.name, "args": block.arguments}
			if with_ids:
				call["id"] = _call_id(block.id)
			signature = _signature(block) if same_model else None
			if signature is None and not signed_call:
				# a newer Gemini refuses a turn whose first call is not signed; of the calls it
				# makes at once it signs only the first
				signature = _NO_SIGNATURE
			signed_call = True
			parts.append(
				{"functionCall": call, "thoughtSignature": signature} if signature else {"functionCall": call}
			)
		elif same_model:
			part = _part(block)
			if part is not None:
				parts.append(part)
		elif isinstance(block, TextContent):
			if block.text.strip():
				parts.append({"text": block.text})
		elif block.thinking.strip() and not block.redacted:
			parts.append({"text": block.thinking})
	return parts


def _part(block: TextContent | ThinkingContent) -> dict[str, Any] | None:
	"""The block as Gemini sent it; None for one with no text and no signature."""
	signature = _signature(block)
	if isinstance(block, ThinkingContent):
		part: dict[str, Any] = {"text": block.thinking, "thought": True}
	else:
		part = {"text": block.text}
	if not part["text"].strip() and not signature:
		return None
	if signature:
		part["thoughtSignature"] = signature
	return part


def _signature(block: TextContent | ThinkingContent | ToolCall) -> str | None:
	if isinstance(block, ThinkingContent):
		return block.thinking_signature
	state = block.provider_state
	signature = state.get("thought_signature") if isinstance(state, dict) else None
	return signature if isinstance(signature, str) and signature else None


def _call_id(call_id: str) -> str:
	"""Gemini takes letters, digits, `_` and `-` in an id, 64 at most; another model's may
	hold more (pi's rule)."""
	return re.sub(r"[^a-zA-Z0-9_-]", "_", call_id)[:64]
