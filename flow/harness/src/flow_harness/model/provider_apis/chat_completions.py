"""OpenAI's chat completions API over plain HTTP: the request most providers accept.

`_openai_messages` writes the transcript as the request's messages, and `_ResponseAssembler` puts
one streamed answer back into ordered content blocks.
"""

from __future__ import annotations

import hashlib
import json
import re
import uuid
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
from flow_harness.model.catalog import ModelFacts, model_facts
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
_MISTRAL_CALL_ID = re.compile(r"[a-zA-Z0-9]{9}")


class ChatCompletionsModel(ProviderApiModel):
	api = "chat_completions"
	path = "/chat/completions"

	@property
	def _compatibility(self) -> ChatCompletionsCompatibility:
		return chat_completions_compatibility(self.provider, self._unprefixed_model_id, self._url)

	def _payload(self, request: ModelRequest, params: dict[str, Any]) -> dict[str, Any]:
		compatibility = self._compatibility
		if params.get("reasoning_effort") in get_args(ReasoningEffort):
			# any other value goes as written
			params = {**_thinking_params(params.pop("reasoning_effort"), self), **params}
		messages = _openai_messages(request, self)
		if compatibility.needs_cache_marks:
			_mark_cache_breakpoints(messages)
		payload: dict[str, Any] = {
			"model": self._unprefixed_model_id,
			"messages": messages,
			**params,
			"stream": True,
		}
		if compatibility.accepts_stream_options:
			payload["stream_options"] = {"include_usage": True}
		if request.tools:
			payload["tools"] = (
				_cache_last_tool(request.tools) if compatibility.needs_cache_marks else request.tools
			)
		if request.max_output_tokens is not None:
			payload[compatibility.max_tokens_field] = request.max_output_tokens
		return payload

	def _request_headers(self) -> dict[str, str]:
		if not self._api_key:
			return self._headers
		return {**self._headers, "Authorization": f"Bearer {self._api_key}"}

	def _assembler(self, request: ModelRequest) -> _ResponseAssembler:
		return _ResponseAssembler(
			emit_deltas=request.stream, tool_display_templates=request.tool_display_templates
		)


@dataclass(frozen=True, slots=True)
class ChatCompletionsCompatibility:
	"""What a provider does differently on this API (pi's compat)."""

	# `max_completion_tokens` on OpenAI's address, for OpenAI's own models, on Grove and on Azure
	max_tokens_field: str = "max_tokens"
	# "deepseek" for DeepSeek's own service, "openrouter" for OpenRouter, "ollama" for Ollama
	thinking_style: str = "openai"
	# not Mistral
	accepts_stream_options: bool = True
	# the model's earlier thinking back as `reasoning_content`; not Groq or Mistral
	accepts_reasoning_content: bool = True
	# a DeepSeek model on any host: `reasoning_content` on every earlier answer, even empty
	requires_reasoning_content: bool = False
	# OpenRouter's Claude, Gemini and MiniMax cache only the prompt parts marked
	needs_cache_marks: bool = False
	# Mistral: 9-character tool call ids
	needs_short_call_ids: bool = False


def chat_completions_compatibility(
	provider: str, unprefixed_model_id: str, url: str
) -> ChatCompletionsCompatibility:
	"""Found from the provider, the model and the address, as pi does."""
	# who serves the model; behind Grove, the vendor in the model id
	vendor = unprefixed_model_id.partition("/")[0] if provider == "grove" else provider
	model_name = unprefixed_model_id.lower()
	# a provider of one's own at a known service's address is that service (pi)
	is_mistral = provider == "mistral" or "api.mistral.ai" in url
	is_openrouter = vendor == "openrouter" or "openrouter.ai" in url
	# DeepSeek's own service: only it has the on/off thinking switch (pi, opencode)
	is_deepseek = vendor == "deepseek" or "deepseek.com" in url
	# a DeepSeek model on any host wants `reasoning_content` back (opencode)
	serves_deepseek = is_deepseek or "deepseek-v4" in model_name
	accepts_reasoning = vendor not in {"groq", "mistral"} and not is_mistral
	if is_deepseek:
		thinking_style = "deepseek"
	elif is_openrouter:
		thinking_style = "openrouter"
	elif vendor in {"ollama", "ollama_chat"}:
		thinking_style = "ollama"
	else:
		thinking_style = "openai"
	# behind a proxy under OpenAI's name; another model there is a server of one's own
	is_openai_model = provider == "openai" and model_facts(f"openai/{unprefixed_model_id}") is not None
	uses_max_completion_tokens = provider in {"grove", "azure"} or is_openai_model or "api.openai.com" in url
	needs_cache_marks = is_openrouter and any(name in model_name for name in ("claude", "gemini", "minimax"))
	return ChatCompletionsCompatibility(
		max_tokens_field="max_completion_tokens" if uses_max_completion_tokens else "max_tokens",
		thinking_style=thinking_style,
		accepts_stream_options=not is_mistral,
		accepts_reasoning_content=accepts_reasoning,
		requires_reasoning_content=serves_deepseek and accepts_reasoning,
		needs_cache_marks=needs_cache_marks,
		needs_short_call_ids=is_mistral,
	)


def _thinking_params(effort: ReasoningEffort, model: ChatCompletionsModel) -> dict[str, Any]:
	"""The nearest level the model has; an unlisted model gets a common level (pi)."""
	facts = model._facts
	efforts = facts.efforts if facts else []
	thinking_style = model._compatibility.thinking_style
	# DeepSeek's on/off switch, for a model that thinks
	uses_deepseek_switch = thinking_style == "deepseek" and (facts is None or facts.thinking is not None)
	if effort == "off":
		if "none" in efforts or thinking_style == "ollama":
			return {"reasoning_effort": "none"}  # Ollama takes it for every model
		if uses_deepseek_switch:
			return {"thinking": {"type": "disabled"}}
		if thinking_style == "openrouter" and facts is not None and facts.can_stop_thinking:
			return {"reasoning": {"enabled": False}}
		# no off switch: the lowest level
		level = _nearest_effort("minimal", efforts)
		return {"reasoning_effort": level} if level else {}
	if thinking_style == "ollama" or facts is None or (facts.thinking is not None and not efforts):
		level = {"minimal": "low", "xhigh": "high", "max": "high"}.get(effort, effort)
	else:
		level = _nearest_effort(effort, efforts)
	if level and uses_deepseek_switch:
		# a level alone does not turn it on
		return {"thinking": {"type": "enabled"}, "reasoning_effort": level}
	return {"reasoning_effort": level} if level else {}


def _nearest_effort(effort: ReasoningEffort, efforts: list[str]) -> str | None:
	"""The level, else the next one up, else the next one down (pi's rule)."""
	position = _EFFORT_LADDER.index(effort)
	for level in (*_EFFORT_LADDER[position:], *reversed(_EFFORT_LADDER[:position])):
		if level in efforts:
			return level
	return None


_CACHE_CONTROL = {"type": "ephemeral"}


def _mark_cache_breakpoints(messages: list[dict[str, Any]]) -> None:
	"""Mark cache boundaries in the prompt."""
	if messages and messages[0]["role"] == "system":
		_mark_content(messages[0])
	for message in reversed(messages):
		if message["role"] in ("user", "tool"):
			_mark_content(message)
			break


def _mark_content(message: dict[str, Any]) -> None:
	"""The mark goes on the last content part, so plain text becomes one."""
	content = message["content"]
	if not content:
		return
	parts = [{"type": "text", "text": content}] if isinstance(content, str) else list(content)
	parts[-1] = {**parts[-1], "cache_control": _CACHE_CONTROL}
	message["content"] = parts


def _cache_last_tool(tools: list[dict[str, Any]]) -> list[dict[str, Any]]:
	"""Mark the tool prefix without changing the request schemas."""
	marked = list(tools)
	marked[-1] = {**marked[-1], "cache_control": _CACHE_CONTROL}
	return marked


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
		choices = chunk.get("choices")
		# Kimi sends it in the choice; with a running count the last one wins
		usage = chunk.get("usage") or (choices[0].get("usage") if choices else None)
		if isinstance(usage, Mapping):
			self.raw_usage = usage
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
		text = delta.get("reasoning_content") or delta.get("reasoning") or _content_parts(delta, "thinking")
		if not text or not isinstance(text, str):
			return []
		if self.blocks and isinstance(self.blocks[-1], ThinkingContent):
			self.blocks[-1].thinking += text
		else:
			self.blocks.append(ThinkingContent(thinking=text))
		return [ThinkingDelta(thinking=text)]

	def _add_text(self, delta: Mapping[str, Any]) -> list[AnyEvent]:
		text = delta.get("content")
		if isinstance(text, list):
			text = _content_parts(delta, "text")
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
			function = fragment.get("function") or {}
			call_id = fragment.get("id")
			unnamed = call_id == "null"  # Mistral's word for no id
			if unnamed:
				call_id = None
			position = self._position(fragment.get("index"), call_id, function.get("name"))
			if position not in self.partial_calls:
				self.partial_calls[position] = {"id": "", "name": "", "arguments": ""}
				self.blocks.append(position)
			parts = self.partial_calls[position]
			if unnamed and not parts["id"]:
				call_id = uuid.uuid4().hex[:9]  # an id of Mistral's shape
			parts["id"] = call_id or parts["id"]
			parts["name"] = function.get("name") or parts["name"]
			# the provider splits the JSON at arbitrary points
			arguments = function.get("arguments") or ""
			# Mistral may send an object
			parts["arguments"] += arguments if isinstance(arguments, str) else json.dumps(arguments)
			# announce only once both halves of the identity have arrived
			if position not in self.announced_calls and parts["id"] and parts["name"]:
				self.announced_calls.add(position)
				events.append(ToolCallStarted(id=parts["id"], name=parts["name"]))
		return events + self._ready_tool_calls()

	def _position(self, index: Any, call_id: str | None, name: str | None) -> int:
		"""The call a fragment belongs to. Without an index, a new id or name starts a call."""
		if isinstance(index, int):
			return index
		last = max(self.partial_calls, default=-1)
		if last < 0:
			return 0
		parts = self.partial_calls[last]
		if (call_id and call_id != parts["id"]) or (not call_id and name and parts["name"]):
			return last + 1
		return last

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
			response_model=self.response_model if self.response_model != model._unprefixed_model_id else None,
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
		input_tokens = _integer(raw.get("prompt_tokens"))
		output_tokens = _integer(raw.get("completion_tokens"))
		thinking = _integer((raw.get("completion_tokens_details") or {}).get("reasoning_tokens"))
		if _integer(raw.get("total_tokens")) == input_tokens + output_tokens + thinking:
			output_tokens += thinking  # xAI counts thinking apart
		usage = Usage(
			input_tokens=input_tokens,  # includes cached tokens
			output_tokens=output_tokens,
			# the second name is DeepSeek's, the third Kimi's
			cache_read_tokens=_integer(
				details.get("cached_tokens") or raw.get("prompt_cache_hit_tokens") or raw.get("cached_tokens")
			),
			cache_write_tokens=_integer(details.get("cache_write_tokens")),
		)
		stated = raw.get("cost")  # OpenRouter's stated cost
		if isinstance(stated, (int, float)) and not isinstance(stated, bool):
			usage.cost = float(stated)
		elif facts is not None:
			usage.cost = facts.cost(usage)
		return usage


def _content_parts(delta: Mapping[str, Any], kind: str) -> str:
	"""Mistral's list of parts; thinking parts hold text parts."""
	content = delta.get("content")
	if not isinstance(content, list):
		return ""
	texts: list[Any] = []
	for part in content:
		if not isinstance(part, Mapping) or part.get("type") != kind:
			continue
		inner = part.get("thinking") if kind == "thinking" else [part]
		texts += [item.get("text") for item in inner or [] if isinstance(item, Mapping)]
	return "".join(text for text in texts if isinstance(text, str))


def _stop_reason(value: str | None, *, has_tools: bool) -> StopReason:
	"""The provider's own signal first; tool calls only upgrade a plain stop. A truncated
	turn must stay "length" so the loop refuses its half-written calls."""
	if value in {"tool_calls", "tool_use"}:
		return "tool_use"
	# the last is Mistral's, for a full context
	if value in {"length", "max_tokens", "MAX_TOKENS", "incomplete", "model_length"}:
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
					"tool_call_id": _call_id(message.tool_call_id, model),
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
				"id": _call_id(call.id, model),
				"type": "function",
				"function": {"name": call.name, "arguments": json.dumps(call.arguments)},
			}
			for call in message.tool_calls
		]
	compatibility = model._compatibility
	if reasoning_parts and compatibility.accepts_reasoning_content:
		assistant["reasoning_content"] = "".join(reasoning_parts)
	elif compatibility.requires_reasoning_content:
		assistant["reasoning_content"] = ""
	return assistant


def _call_id(call_id: str, model: ChatCompletionsModel) -> str:
	"""Mistral's older models need 9-character ids; others are hashed to that shape."""
	if not model._compatibility.needs_short_call_ids or _MISTRAL_CALL_ID.fullmatch(call_id):
		return call_id
	return hashlib.sha256(call_id.encode()).hexdigest()[:9]
