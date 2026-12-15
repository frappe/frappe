"""Flow's own client for Anthropic's messages API. What it shares with the chat completions
client (one attempt, retries, cancellation, reading the stream) is tested there."""

import asyncio
import json

import httpx
import pytest

from flow_harness.events import (
	AssistantMessage,
	AttachmentContent,
	DisplaySegment,
	TextContent,
	ThinkingContent,
	ToolCall,
	ToolResult,
	UserMessage,
)
from flow_harness.model import ModelRequest, ProviderError
from flow_harness.model.catalog import ModelFacts, model_facts
from flow_harness.model.provider_apis.anthropic_messages import (
	AnthropicMessagesModel,
	_anthropic_messages,
	_thinking_params,
)

FACTS = ModelFacts(
	context_window=1_000_000,
	max_output_tokens=128_000,
	supports_images=True,
	prices={"input": 5, "output": 25, "cache_read": 0.5, "cache_write": 6.25},
)
CACHED = {"type": "ephemeral"}
IMAGE = AttachmentContent(id="a1", kind="image", name="shot.jpg", mime_type="image/jpeg", size=2)
PICTURE = {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": "+/8="}}
DONE = {"type": "message_stop"}


def _start(**usage) -> dict:
	usage = {"input_tokens": 12, "output_tokens": 1, **usage}
	return {
		"type": "message_start",
		"message": {"id": "msg_1", "model": "anthropic/claude-x", "usage": usage},
	}


def _block(index: int, **block) -> dict:
	return {"type": "content_block_start", "index": index, "content_block": block}


def _delta(index: int, **delta) -> dict:
	return {"type": "content_block_delta", "index": index, "delta": delta}


def _stop(index: int) -> dict:
	return {"type": "content_block_stop", "index": index}


def _end(stop_reason: str | None = "end_turn", **usage) -> dict:
	usage = {"output_tokens": 4, **usage}
	delta = {"stop_reason": stop_reason, "stop_details": None}
	return {"type": "message_delta", "delta": delta, "usage": usage}


def _text(index: int, text: str) -> list[dict]:
	return [_block(index, type="text", text=""), _delta(index, type="text_delta", text=text), _stop(index)]


def _sse(*events: dict) -> str:
	return "".join(f"event: {event['type']}\ndata: {json.dumps(event)}\n\n" for event in events)


def _answer(text: str = "ok") -> str:
	return _sse(_start(), *_text(0, text), _end(), DONE)


def _model(handler, **kwargs) -> AnthropicMessagesModel:
	"""A model whose provider is `handler`, or always answers with the body given."""
	if not callable(handler):
		body = handler

		def handler(request):
			return httpx.Response(200, text=body)

	return AnthropicMessagesModel(
		"grove/anthropic/claude-x",
		provider="grove",
		unprefixed_model_id="anthropic/claude-x",
		api_base="https://ai.example.com/anthropic/",
		api_key="key",
		client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
		**kwargs,
	)


async def _collect(model, messages=None, **request):
	messages = messages if messages is not None else [UserMessage(content="hi")]
	run = model.run(ModelRequest(messages=messages, **request))
	# bounded, so a wait that never ends fails the test
	return await asyncio.wait_for(_events(run), timeout=2)


async def _events(run):
	return [event async for event in run]


def _wire(messages, **model) -> list[dict]:
	request = ModelRequest(messages=messages, resolve_attachment=lambda _id: b"\xfb\xff")
	return _anthropic_messages(request, _model("", **model))


# --- the request -----------------------------------------------------------


async def test_sends_one_streamed_request_in_anthropics_words():
	sent = []

	def handler(request):
		sent.append(request)
		return httpx.Response(200, text=_answer())

	tools = [
		{"type": "function", "function": {"name": "bash", "description": "Run it", "parameters": {}}},
		{
			"type": "function",
			"function": {
				"name": "pick",
				# Anthropic refuses a choice between schemas at the root
				"parameters": {
					"anyOf": [{"required": ["a"]}],
					"oneOf": [{"required": ["a"]}],
					"allOf": [{"required": ["a"]}],
					"properties": {"a": {"type": "string"}},
				},
			},
		},
	]
	params = {"temperature": 0, "output_config": {"effort": "high"}, "timeout": 300, "stream": False}
	model = _model(handler, headers={"X-Team": "a"}, params=params, facts=FACTS)
	await _collect(model, system_prompt="be brief", tools=tools, params={"output_config": {"effort": "low"}})

	request = sent[0]
	assert (request.method, str(request.url)) == ("POST", "https://ai.example.com/anthropic/v1/messages")
	assert (request.headers["x-api-key"], request.headers["x-team"]) == ("key", "a")
	assert request.headers["anthropic-version"] == "2023-06-01"
	assert "authorization" not in request.headers
	# the request's params win over the model's, and neither can turn the stream off; the
	# prompt is cached up to the tools, the system prompt and the last thing the user said
	assert json.loads(request.content) == {
		"model": "anthropic/claude-x",
		"max_tokens": 128_000,
		"messages": [{"role": "user", "content": [{"type": "text", "text": "hi", "cache_control": CACHED}]}],
		"temperature": 0,
		"output_config": {"effort": "low"},
		"stream": True,
		"system": [{"type": "text", "text": "be brief", "cache_control": CACHED}],
		"tools": [
			{
				"name": "bash",
				"description": "Run it",
				"input_schema": {"type": "object", "properties": {}},
				"eager_input_streaming": True,
			},
			{
				"name": "pick",
				"input_schema": {"type": "object", "properties": {"a": {"type": "string"}}},
				"eager_input_streaming": True,
				"cache_control": CACHED,
			},
		],
	}
	# `timeout` is how long Flow waits, not a field of the request
	assert request.extensions["timeout"]["read"] == 300

	# the output cap is required: the caller's, else the model's own, else one for any model
	await _collect(model, max_output_tokens=64, params={"max_tokens": 9})
	assert json.loads(sent[1].content)["max_tokens"] == 64
	bare = _model(handler)
	bare._api_key = None
	await _collect(bare, system_prompt="")
	assert json.loads(sent[2].content) == {
		"model": "anthropic/claude-x",
		"max_tokens": 32_000,
		"messages": [{"role": "user", "content": [{"type": "text", "text": "hi", "cache_control": CACHED}]}],
		"stream": True,
	}
	assert "x-api-key" not in sent[2].headers
	await _collect(model, params={"max_tokens": 500})
	assert json.loads(sent[3].content)["max_tokens"] == 500


async def test_a_thinking_level_goes_out_in_anthropics_fields_as_the_model_takes_them():
	sent = []

	def handler(request):
		sent.append(json.loads(request.content))
		return httpx.Response(200, text=_answer())

	async def thinking(model, effort, **kwargs):
		"""The thinking fields sent for a session at `effort`."""
		facts = model_facts(f"anthropic/{model}")
		await _collect(_model(handler, facts=facts, **kwargs), params={"reasoning_effort": effort})
		assert "reasoning_effort" not in sent[-1]
		return {key: sent[-1][key] for key in ("thinking", "output_config") if key in sent[-1]}

	# a Claude that thinks adaptively takes an effort, clamped to the ones it has
	summarized = {"type": "adaptive", "display": "summarized"}
	for model, effort, level in (
		("claude-opus-5", "minimal", "low"),
		("claude-opus-5", "medium", "medium"),
		("claude-opus-5", "xhigh", "xhigh"),
		("claude-opus-5", "max", "max"),
		("claude-sonnet-4-6", "xhigh", "high"),
		("claude-sonnet-4-6", "max", "max"),
	):
		assert await thinking(model, effort) == {"thinking": summarized, "output_config": {"effort": level}}
	# one too new for the bundled list thinks only as its own params say, as in pi
	assert await thinking("claude-opus-9", "high") == {}
	own = await thinking("claude-opus-9", "high", params={"reasoning_effort": "xhigh"})
	assert own == {"thinking": summarized, "output_config": {"effort": "xhigh"}}
	# an older one takes a token budget, whether or not it also takes an effort
	for model in ("claude-haiku-4-5", "claude-opus-4-5"):
		for effort, budget in (("minimal", 1024), ("medium", 8192), ("high", 16384), ("max", 16384)):
			assert await thinking(model, effort) == {"thinking": {"type": "enabled", "budget_tokens": budget}}
	# "off" is sent to a Claude that can stop thinking; one that cannot would refuse the request,
	# so it is asked to think the least it can
	for model in ("claude-opus-5", "claude-sonnet-4-6", "claude-haiku-4-5"):
		assert await thinking(model, "off") == {"thinking": {"type": "disabled"}}, model
	for model in ("claude-fable-5-2", "claude-opus-5-5", "claude-sonnet-5-5"):
		assert await thinking(model, "off") == {"output_config": {"effort": "low"}}, model
	assert await thinking("claude-opus-9", "off") == {}  # not in the list: nothing is known to be safe
	# a value that is no level of Flow's sets nothing
	for effort in ("none", "HIGH", 3, {"effort": "high"}, None):
		assert await thinking("claude-opus-5", effort) == {}, effort

	# the session's level stands over the one in the model's params
	assert await thinking("claude-opus-5", "off", params={"reasoning_effort": "max"}) == {
		"thinking": {"type": "disabled"}
	}
	model = _model(handler, facts=model_facts("anthropic/claude-opus-5"), params={"reasoning_effort": "max"})
	await _collect(model)
	assert (sent[-1]["thinking"], sent[-1]["output_config"]) == (summarized, {"effort": "max"})
	# and the params' own fields over both
	own = {"thinking": {"type": "adaptive"}, "output_config": {"effort": "low"}}
	assert await thinking("claude-opus-5", "max", params=own) == own
	# also when they set one field alone: "off" beside an effort of xhigh would be refused
	for own in ({"output_config": {"effort": "xhigh"}}, {"thinking": {"type": "disabled"}}):
		for effort in ("off", "max"):
			assert await thinking("claude-opus-5", effort, params=own) == own, effort


def test_a_claude_thinks_on_a_budget_or_an_effort_by_its_version():
	def sent(unprefixed_model_id, efforts, level="high"):
		facts = ModelFacts(
			context_window=200_000,
			max_output_tokens=64_000,
			supports_images=True,
			prices={},
			thinking=[{"type": "effort", "values": efforts}],
		)
		model = AnthropicMessagesModel(
			f"azure/{unprefixed_model_id}",
			provider="azure",
			unprefixed_model_id=unprefixed_model_id,
			api_base="https://x.test",
			facts=facts,
		)
		return _thinking_params(level, model)

	budget = {"thinking": {"type": "enabled", "budget_tokens": 16384}}
	effort = {"thinking": {"type": "adaptive", "display": "summarized"}, "output_config": {"effort": "high"}}
	with_max, without_max = ["low", "high", "max"], ["low", "high"]
	# an older Claude takes a budget whatever its row lists; a date after the name is no version
	for unprefixed_model_id in (
		"claude-3-7-sonnet-20250219",
		"claude-sonnet-4-20250514",
		"claude-opus-4-1",
		"Claude-Haiku-4-5",
		"anthropic/claude-opus-4.5",
	):
		assert sent(unprefixed_model_id, with_max) == budget, unprefixed_model_id
	# Claude 3.5 and older are not on a budget either
	assert sent("claude-3-5-sonnet-20241022", with_max) == effort
	# an older one stops thinking when told to, whatever its row lists
	assert sent("claude-opus-4-5", without_max, "off") == {"thinking": {"type": "disabled"}}
	assert sent("claude-opus-4-7", without_max, "off") == {"output_config": {"effort": "low"}}
	# a level the row lacks becomes the nearest one it has
	assert sent("claude-fable-5-2", ["low", "high", "xhigh"], "max")["output_config"] == {"effort": "xhigh"}
	assert sent("claude-sonnet-4-6", with_max, "xhigh")["output_config"] == {"effort": "high"}
	# a newer one takes an effort, also where its row has no "max", as Azure's Fable rows
	for unprefixed_model_id in ("claude-sonnet-4-6", "claude-opus-4-7", "claude-fable-5-2", "claude-opus-5"):
		assert sent(unprefixed_model_id, without_max) == effort, unprefixed_model_id
	# another maker's model, and a Claude named without its version, go by the row
	for unprefixed_model_id in ("qwen4-max", "claude-opus-latest"):
		assert sent(unprefixed_model_id, without_max) == budget, unprefixed_model_id
		assert sent(unprefixed_model_id, with_max) == effort, unprefixed_model_id


async def test_a_thinking_budget_takes_at_most_half_of_the_output_cap():
	sent = []

	def handler(request):
		sent.append(json.loads(request.content))
		return httpx.Response(200, text=_answer())

	model = _model(handler, facts=FACTS, params={"thinking": {"type": "enabled", "budget_tokens": 16_384}})
	for cap in (None, 13_000, 2_048, 2_047):
		await _collect(model, max_output_tokens=cap)

	assert sent[0]["thinking"] == {"type": "enabled", "budget_tokens": 16_384}
	# room is left for the answer
	assert sent[1]["thinking"] == {"type": "enabled", "budget_tokens": 6_500}
	assert sent[2]["thinking"] == {"type": "enabled", "budget_tokens": 1024}
	# and a cap with no room for the smallest budget sends no thinking at all
	assert "thinking" not in sent[3]
	# thinking set another way is sent as it is
	adaptive = {"type": "adaptive", "display": "summarized"}
	await _collect(_model(handler, params={"thinking": adaptive}), max_output_tokens=64)
	assert sent[4]["thinking"] == adaptive


def test_writes_the_transcript_as_messages():
	calls = [
		ToolCall(id="c1", name="read", arguments={"path": "a"}),
		ToolCall(id="fn.read-1:b", name="ls", arguments={}),
		ToolCall(id="c3", name="ls", arguments={}),
	]
	messages = [
		UserMessage(content=[TextContent(text="look"), IMAGE]),
		AssistantMessage(content=[TextContent(text="on it"), TextContent(text=" \n"), *calls]),
		ToolResult(tool_call_id="c1", name="read", content="done"),
		ToolResult(tool_call_id="fn.read-1:b", name="ls", content="no such folder", is_error=True),
		ToolResult(tool_call_id="c3", name="ls", content="", is_error=True),
		UserMessage(content="and then?"),
		AssistantMessage(content=[]),  # an empty turn is left out
		UserMessage(content=" \n"),  # and so is a message with nothing in it
		AssistantMessage(content="hello"),
		UserMessage(content=[IMAGE]),
	]

	assert _wire(messages, facts=FACTS) == [
		{"role": "user", "content": [{"type": "text", "text": "look"}, PICTURE]},
		{
			"role": "assistant",
			"content": [
				{"type": "text", "text": "on it"},  # a blank text block is rejected
				{"type": "tool_use", "id": "c1", "name": "read", "input": {"path": "a"}},
				# another model's id may hold characters Anthropic refuses
				{"type": "tool_use", "id": "fn_read-1_b", "name": "ls", "input": {}},
				{"type": "tool_use", "id": "c3", "name": "ls", "input": {}},
			],
		},
		# the results of one turn's calls go in one message, with what the user said next
		{
			"role": "user",
			"content": [
				{"type": "tool_result", "tool_use_id": "c1", "content": "done"},
				{
					"type": "tool_result",
					"tool_use_id": "fn_read-1_b",
					"content": "no such folder",
					"is_error": True,
				},
				# an error with no text is not marked: Anthropic wants text with one
				{"type": "tool_result", "tool_use_id": "c3", "content": ""},
				{"type": "text", "text": "and then?"},
			],
		},
		{"role": "assistant", "content": [{"type": "text", "text": "hello"}]},
		{"role": "user", "content": [{**PICTURE, "cache_control": CACHED}]},
	]
	assert _wire([UserMessage(content=" \n")]) == []


def test_tool_images_follow_the_whole_batch_and_go_only_to_a_model_that_sees():
	calls = [ToolCall(id="c1", name="shot", arguments={}), ToolCall(id="c2", name="shot", arguments={})]
	messages = [
		AssistantMessage(content=calls),
		ToolResult(tool_call_id="c1", name="shot", content="one", attachments=[IMAGE]),
		# the transcript ends on the results when the loop asks for the next turn
		ToolResult(tool_call_id="c2", name="shot", content="two", attachments=[IMAGE]),
	]
	results = [
		{"type": "tool_result", "tool_use_id": "c1", "content": "one"},
		{"type": "tool_result", "tool_use_id": "c2", "content": "two"},
	]
	preface = {"type": "text", "text": "Images returned by the tool calls above:"}

	# every result comes first, then the images, all in the one user message
	wire = _wire(messages, facts=FACTS)
	assert [message["role"] for message in wire] == ["assistant", "user"]
	assert wire[1]["content"] == [*results, preface, PICTURE, {**PICTURE, "cache_control": CACHED}]

	# the images stay with their batch, once, when the chat goes on
	later = [*messages, AssistantMessage(content="seen"), UserMessage(content="next")]
	wire = _wire(later, facts=FACTS)
	assert [message["role"] for message in wire] == ["assistant", "user", "assistant", "user"]
	assert wire[1]["content"] == [*results, preface, PICTURE, PICTURE]
	assert wire[3]["content"] == [{"type": "text", "text": "next", "cache_control": CACHED}]

	blind = ModelFacts(None, None, supports_images=False, prices={})
	wire = _wire(messages, facts=blind)
	assert wire[1]["content"][0]["content"] == "one\n(image contents unavailable to the current model)"
	assert [block["type"] for block in wire[1]["content"]] == ["tool_result", "tool_result"]
	shown = [UserMessage(content=[TextContent(text="look"), IMAGE])]
	assert _wire(shown, facts=blind)[0]["content"][0]["text"] == (
		"look\n[Attached image: shot.jpg]\n(image contents unavailable to the current model)"
	)


def test_replays_thinking_only_to_the_model_that_wrote_it():
	content = [
		ThinkingContent(thinking="plan", thinking_signature="sig"),
		ThinkingContent(thinking="", thinking_signature="hidden"),  # thinking the model did not show
		ThinkingContent(thinking="", thinking_signature="opaque", redacted=True),
		ThinkingContent(thinking="cut off"),  # unsigned: the stream ended inside it
		ThinkingContent(thinking="", redacted=True),
		TextContent(text="answer"),
	]

	def wire(model="grove/anthropic/claude-x", api="anthropic_messages"):
		turn = AssistantMessage(content=content, api=api, provider="grove", model=model)
		return _wire([turn])[0]["content"]

	assert wire() == [
		{"type": "thinking", "thinking": "plan", "signature": "sig"},
		{"type": "thinking", "thinking": "", "signature": "hidden"},
		{"type": "redacted_thinking", "data": "opaque"},
		{"type": "text", "text": "answer"},
	]
	# a turn LiteLLM recorded for this model is still this model's
	assert wire(api="litellm") == wire()
	# another model gets the thinking it can read as plain text
	assert wire(model="grove/acme/other") == [
		{"type": "text", "text": "plan"},
		{"type": "text", "text": "cut off"},
		{"type": "text", "text": "answer"},
	]


def test_drops_failed_turns_and_the_results_answering_them():
	failed = AssistantMessage(content="partial", stop_reason="error")
	aborted = AssistantMessage(
		content=[ToolCall(id="c1", name="read", arguments={"path": "a.txt"})], stop_reason="aborted"
	)
	repair = ToolResult(tool_call_id="c1", name="read", content="interrupted", is_error=True)

	# a call and its answer must both be dropped
	assert _wire([failed, aborted, repair]) == []


def test_a_good_turn_keeps_its_result_when_a_failed_turn_used_its_call_id():
	def turn(stop_reason):
		return AssistantMessage(
			content=[ToolCall(id="c0", name="read", arguments={})], stop_reason=stop_reason
		)

	messages = [
		UserMessage(content="hi"),
		turn("aborted"),
		ToolResult(tool_call_id="c0", name="read", content="interrupted", is_error=True),
		UserMessage(content="again"),
		turn("tool_use"),
		ToolResult(tool_call_id="c0", name="read", content="A"),
	]

	wire = _wire(messages)

	assert [message["role"] for message in wire] == ["user", "assistant", "user"]
	assert wire[-1]["content"][0]["content"] == "A"


# --- the answer ------------------------------------------------------------


async def test_streams_thinking_text_tools_and_usage():
	sse = _sse(
		_start(input_tokens=200_000, cache_read_input_tokens=700_000, cache_creation_input_tokens=100_000),
		{"type": "ping"},
		_block(0, type="thinking", thinking="", signature=""),
		_delta(0, type="thinking_delta", thinking="pl"),
		_delta(0, type="thinking_delta", thinking="an"),
		_delta(0, type="thinking_delta", thinking=""),
		_delta(0, type="signature_delta", signature="si"),
		_delta(0, type="signature_delta", signature="g"),
		_stop(0),
		_block(1, type="redacted_thinking", data="opaque"),
		_stop(1),
		_block(2, type="text", text=""),
		_delta(2, type="text_delta", text="run"),
		_delta(2, type="text_delta", text="ning"),
		_delta(2, type="text_delta", text=""),
		_stop(2),
		_block(3, type="tool_use", id="c1", name="bash", input={}),
		_delta(3, type="input_json_delta", partial_json=""),
		_delta(3, type="input_json_delta", partial_json='{"comm'),
		_delta(3, type="input_json_delta", partial_json='and":"pwd"}'),
		_stop(3),
		_block(4, type="tool_use", id="c2", name="refresh", input={}),
		_stop(4),
		_end("tool_use", output_tokens=100_000),
		DONE,
	)
	events = await _collect(_model(sse, facts=FACTS))

	assert [event.type for event in events] == [
		"thinking_delta",
		"thinking_delta",
		"text_delta",
		"text_delta",
		"tool_call_started",
		"tool_call_display_ready",
		"tool_call_started",
		"tool_call_display_ready",  # a call without arguments is ready once its block ends
		"assistant_message",
		"usage",
	]
	# each delta carries only what is new
	assert [event.thinking for event in events[:2]] == ["pl", "an"]
	assert [event.text for event in events[2:4]] == ["run", "ning"]
	assert (events[4].id, events[4].name) == ("c1", "bash")
	# a call is ready to show once its arguments are whole
	assert (events[5].id, events[5].name, events[5].arguments) == ("c1", "bash", {"command": "pwd"})
	message, usage = events[-2:]
	assert message.content == [
		ThinkingContent(thinking="plan", thinking_signature="sig"),
		ThinkingContent(thinking="", thinking_signature="opaque", redacted=True),
		TextContent(text="running"),
		ToolCall(id="c1", name="bash", arguments={"command": "pwd"}),
		ToolCall(id="c2", name="refresh", arguments={}),
	]
	assert (message.api, message.provider) == ("anthropic_messages", "grove")
	assert (message.model, message.response_model) == ("grove/anthropic/claude-x", None)
	assert (message.stop_reason, message.response_id, message.error_message) == ("tool_use", "msg_1", None)
	# Anthropic counts cached tokens apart from the input; Flow's input holds them too
	assert (usage.input_tokens, usage.output_tokens) == (1_000_000, 100_000)
	assert (usage.cache_read_tokens, usage.cache_write_tokens) == (700_000, 100_000)
	# 200k fresh input at $5, 700k read at $0.50, 100k written at $6.25, 100k output at $25
	assert usage.cost == pytest.approx(1.0 + 0.35 + 0.625 + 2.5)


async def test_a_request_that_does_not_stream_gets_the_answer_alone():
	sse = _sse(
		_start(), *_text(0, "hello"), _block(1, type="tool_use", id="c1", name="refresh"), _end(), DONE
	)
	events = await _collect(_model(sse), stream=False)

	assert [event.type for event in events] == ["assistant_message", "usage"]
	# tool calls turn a plain stop into a tool turn
	assert (events[0].text, events[0].tool_calls[0].name, events[0].stop_reason) == (
		"hello",
		"refresh",
		"tool_use",
	)
	# a model the list does not have costs nothing
	assert (events[1].input_tokens, events[1].output_tokens, events[1].cost) == (12, 4, 0)


async def test_the_last_event_corrects_the_usage_and_the_message_names_the_model_that_answered():
	start = _start(input_tokens=9_000, cache_read_input_tokens=None)
	start["message"]["model"] = "claude-x-20260101"
	# a count the last event leaves out or sends as null keeps its first value
	end = _end(input_tokens=70, cache_read_input_tokens=2_000, output_tokens=None)
	events = await _collect(_model(_sse(start, *_text(0, "ok"), end, DONE)))

	message, usage = events[-2:]
	assert message.response_model == "claude-x-20260101"
	assert (usage.input_tokens, usage.cache_read_tokens, usage.output_tokens) == (2_070, 2_000, 1)


async def test_leaves_out_what_it_cannot_send_back_or_does_not_know():
	sse = _sse(
		_start(),
		_block(0, type="text", text=""),  # an empty text block is rejected when sent back
		_stop(0),
		_block(1, type="server_tool_use", id="s1", name="web_search", input={}),
		_delta(1, type="input_json_delta", partial_json="{}"),
		_stop(1),
		_delta(7, type="text_delta", text="lost"),  # a delta for a block that never opened
		{"type": "content_block_delta", "index": 2},
		*_text(2, "found"),
		{"type": "message_delta"},
		_end(),
		DONE,
	)
	events = await _collect(_model(sse))

	assert [event.type for event in events] == ["text_delta", "assistant_message", "usage"]
	assert events[-2].content == [TextContent(text="found")]


async def test_shows_a_tool_call_before_its_large_arguments_finish():
	sse = _sse(
		_start(),
		_block(0, type="tool_use", id="c1", name="write", input={}),
		_delta(0, type="input_json_delta", partial_json='{"path":"a.txt","content":"'),
		_delta(0, type="input_json_delta", partial_json='long"}'),
		_stop(0),
		_end("tool_use"),
		DONE,
	)
	events = await _collect(_model(sse), tool_display_templates={"write": "Write {{ path }}"})

	# shown once, as soon as the argument its display needs is whole
	assert [event.type for event in events[:3]] == [
		"tool_call_started",
		"tool_call_display_ready",
		"assistant_message",
	]
	assert events[1].arguments == {"path": "a.txt"}
	assert events[1].display == [DisplaySegment(text="Write "), DisplaySegment(text="a.txt", arg="path")]
	assert events[2].tool_calls[0].arguments == {"path": "a.txt", "content": "long"}
	assert events[2].tool_calls[0].display == events[1].display


async def test_a_call_cut_off_at_the_output_cap_goes_back_to_the_model_as_an_error():
	sse = _sse(
		_start(),
		_block(0, type="tool_use", id="c1", name="bash", input={}),
		_delta(0, type="input_json_delta", partial_json='{"command": "pw'),
		_stop(0),
		_end("max_tokens"),
		DONE,
	)
	message = (await _collect(_model(sse)))[-2]

	# a turn cut off at the output cap stays "length": the loop refuses its half-written calls
	assert message.stop_reason == "length"
	assert (message.tool_calls[0].arguments, "Invalid JSON" in message.tool_calls[0].error) == ({}, True)


async def test_the_providers_stop_reason_decides_how_the_turn_stopped():
	for stop_reason, expected in (
		("end_turn", "stop"),
		("stop_sequence", "stop"),
		("pause_turn", "stop"),
		("max_tokens", "length"),
		("model_context_window_exceeded", "length"),
		("tool_use", "tool_use"),
		("refusal", "error"),
	):
		message = (await _collect(_model(_sse(_start(), *_text(0, "ok"), _end(stop_reason), DONE))))[-2]
		assert message.stop_reason == expected, stop_reason
		error = "The provider stopped the answer: refusal" if expected == "error" else None
		assert message.error_message == error, stop_reason

	# a refusal says why when the model does
	end = _end("refusal")
	end["delta"]["stop_details"] = {"type": "refusal", "category": "cyber", "explanation": "Not this."}
	message = (await _collect(_model(_sse(_start(), end, DONE))))[-2]
	assert (message.stop_reason, message.error_message) == (
		"error",
		"The provider stopped the answer: Not this.",
	)


# --- failures --------------------------------------------------------------


async def test_a_stream_that_ends_early_or_with_an_error_is_retried(monkeypatch):
	monkeypatch.setattr("flow_harness.model.retry._retry_delay_seconds", lambda error, index: 0)
	overloaded = {"type": "error", "error": {"type": "overloaded_error", "message": "Overloaded"}}
	bodies = [
		_sse(_start(), *_text(0, "half"), overloaded),
		_sse(_start(), *_text(0, "half")),  # no stop reason: the answer is not whole
		_answer("whole"),
	]
	events = await _collect(_model(lambda request: httpx.Response(200, text=bodies.pop(0))))

	assert [event.type for event in events] == [
		"text_delta",
		"retry",
		"retry",
		"text_delta",
		"retry",
		"retry",
		"text_delta",
		"assistant_message",
		"usage",
	]
	assert [event.kind for event in events if event.type == "retry" and event.status == "scheduled"] == [
		"overloaded",
		"transport",
	]
	assert events[-2].text == "whole"


async def test_keeps_an_answer_whose_stream_broke_after_it_finished():
	failed = {"type": "error", "error": {"type": "api_error", "message": "upstream broke off the stream"}}
	events = await _collect(_model(_sse(_start(), *_text(0, "whole"), _end(), failed)))

	assert (events[-2].text, events[-2].stop_reason, events[-1].output_tokens) == ("whole", "stop", 4)


async def test_a_turn_cancelled_while_it_streams_is_aborted_with_what_it_holds():
	class Stalled(httpx.AsyncByteStream):
		"""Sends the start of an answer and then nothing more."""

		async def __aiter__(self):
			yield _sse(_start(), _block(0, type="tool_use", id="c1", name="bash", input={})).encode()
			await asyncio.Event().wait()

	cancellation = asyncio.Event()
	model = _model(lambda request: httpx.Response(200, stream=Stalled()))
	run = model.run(ModelRequest(messages=[UserMessage(content="hi")], cancellation=cancellation))
	events = []

	async def read():
		async for event in run:
			events.append(event)
			if event.type == "tool_call_started":
				cancellation.set()

	await asyncio.wait_for(read(), timeout=1)
	assert [event.type for event in events] == ["tool_call_started", "assistant_message", "usage"]
	# "aborted", not a tool turn: the loop must not run a call that was never finished
	assert (events[1].stop_reason, events[1].tool_calls[0].id) == ("aborted", "c1")


async def test_permanent_failures_are_typed_and_not_retried():
	calls = []
	body = {"type": "error", "error": {"type": "invalid_request_error", "message": "prompt is too long"}}

	def handler(request):
		calls.append(request)
		return httpx.Response(400, json=body)

	with pytest.raises(ProviderError) as raised:
		await _collect(_model(handler))

	error = raised.value
	assert (error.kind, error.retryable, error.status_code, error.provider) == (
		"context_overflow",
		False,
		400,
		"grove",
	)
	assert error.detail == "invalid_request_error: prompt is too long"
	assert len(calls) == 1


async def test_refused_thinking_blocks_are_left_out_of_the_retry_and_of_later_turns(monkeypatch):
	monkeypatch.setattr("flow_harness.model.retry._retry_delay_seconds", lambda error, index: 0)
	sent, bodies = [], []
	refusal = (
		"messages.1.content.0: Invalid `signature` in `thinking` block. "
		"The block is bound to a different conversation."
	)

	def handler(request):
		bodies.append(json.loads(request.content))
		sent.append(bodies[-1]["messages"])
		if any(block["type"] == "thinking" for message in sent[-1] for block in message["content"]):
			error = {"type": "error", "error": {"type": "invalid_request_error", "message": refusal}}
			return httpx.Response(400, json=error)
		return httpx.Response(200, text=_answer())

	def turn(*content):
		return AssistantMessage(content=list(content), provider="grove", model="grove/anthropic/claude-x")

	messages = [
		UserMessage(content="go"),
		turn(
			ThinkingContent(thinking="plan", thinking_signature="sig"),
			ToolCall(id="c1", name="ls", arguments={}),
		),
		ToolResult(tool_call_id="c1", name="ls", content="a.txt"),
		turn(ThinkingContent(thinking="", thinking_signature="opaque", redacted=True)),  # only thinking
		UserMessage(content="next"),
	]
	model = _model(handler)
	events = await _collect(model, messages, system_prompt="be brief")

	assert [event.type for event in events] == ["retry", "retry", "text_delta", "assistant_message", "usage"]
	# only the messages differ
	assert {**bodies[1], "messages": sent[0]} == bodies[0]
	assert [[message["role"] for message in wire] for wire in sent] == [
		["user", "assistant", "user", "assistant", "user"],
		["user", "assistant", "user", "user"],  # a turn that was only thinking goes too
	]
	assert sent[1][1]["content"] == [{"type": "tool_use", "id": "c1", "name": "ls", "input": {}}]
	# the next turn does not ask twice
	await _collect(model, messages)
	assert len(sent) == 3 and sent[2] == sent[1]

	# a refusal that leaving the blocks out does not cure is not retried again
	def refuse(request):
		sent.append(None)
		return httpx.Response(400, json={"type": "error", "error": {"message": refusal}})

	del sent[:]
	with pytest.raises(ProviderError) as raised:
		await _collect(_model(refuse), messages)
	assert (len(sent), raised.value.kind) == (2, "invalid_request")
