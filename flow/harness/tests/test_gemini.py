"""Flow's own client for Gemini's generateContent API."""

import asyncio
import json

import httpx
import pytest

from flow_harness.events import (
	AssistantMessage,
	AttachmentContent,
	TextContent,
	ThinkingContent,
	ToolCall,
	ToolResult,
	UserMessage,
)
from flow_harness.model import ModelRequest, ProviderError
from flow_harness.model.catalog import ModelFacts
from flow_harness.model.provider_apis.gemini import GeminiModel, _gemini_messages


def _facts(*thinking: dict, thinks: bool = True) -> ModelFacts:
	return ModelFacts(
		context_window=1_048_576,
		max_output_tokens=65_536,
		supports_images=True,
		prices={"input": 2, "output": 12, "cache_read": 0.2},
		thinking=list(thinking) if thinks else None,
	)


LEVELS = _facts({"type": "effort", "values": ["low", "medium", "high"]})
FLASH_25 = _facts({"type": "toggle"}, {"type": "budget_tokens", "min": 0, "max": 24576})
PRO_25 = _facts({"type": "budget_tokens", "min": 128, "max": 32768})
TOGGLE = _facts({"type": "toggle"})
PLAIN = _facts(thinks=False)
UNLISTED_LEVELS = _facts()  # thinks, without listing how
TOOL = {"type": "function", "function": {"name": "read", "description": "Read a file", "parameters": {}}}
IMAGE = AttachmentContent(id="a1", kind="image", name="shot.jpg", mime_type="image/jpeg", size=2)
STOP = {"candidates": [{"finishReason": "STOP"}]}


def _sse(*chunks: dict) -> str:
	return "".join(f"data: {json.dumps(chunk)}\r\n\r\n" for chunk in chunks)


def _parts(*parts: dict, **candidate) -> dict:
	return {"candidates": [{"content": {"role": "model", "parts": list(parts)}, **candidate}]}


def _model(handler, unprefixed_model_id: str = "gemini-3-pro", **kwargs) -> GeminiModel:
	"""A model whose provider is `handler`, or always answers with the body given."""
	if not callable(handler):
		body = handler

		def handler(request):
			return httpx.Response(200, text=body)

	return GeminiModel(
		f"gemini/{unprefixed_model_id}",
		provider="gemini",
		unprefixed_model_id=unprefixed_model_id,
		api_base="https://api.example.com/v1beta/",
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


async def _payload(model_kwargs: dict, **request) -> dict:
	sent = []

	def handler(request):
		sent.append(json.loads(request.content))
		return httpx.Response(200, text=_sse(_parts({"text": "ok"}), STOP))

	await _collect(_model(handler, **model_kwargs), **request)
	return sent[0]


def _contents(messages, unprefixed_model_id: str = "gemini-3-pro", **kwargs) -> list[dict]:
	request = ModelRequest(messages=messages, resolve_attachment=lambda _id: b"\xfb\xff")
	return _gemini_messages(request, _model("", unprefixed_model_id, **kwargs))


def _said(*content, model: str = "gemini/gemini-3-pro", api: str = "gemini", **kwargs) -> AssistantMessage:
	provider = model.split("/")[0]
	return AssistantMessage(content=list(content), api=api, provider=provider, model=model, **kwargs)


async def test_sends_one_streamed_request_in_the_apis_words():
	sent = []

	def handler(request):
		sent.append(request)
		return httpx.Response(200, text=_sse(_parts({"text": "ok"}), STOP))

	model = _model(handler, facts=PLAIN, params={"temperature": 0, "timeout": 30})
	await _collect(model, system_prompt="be useful", tools=[TOOL], max_output_tokens=8)

	request = sent[0]
	assert str(request.url) == (
		"https://api.example.com/v1beta/models/gemini-3-pro:streamGenerateContent?alt=sse"
	)
	assert request.headers["x-goog-api-key"] == "key"
	assert json.loads(request.content) == {
		"contents": [{"role": "user", "parts": [{"text": "hi"}]}],
		"systemInstruction": {"parts": [{"text": "be useful"}]},
		"tools": [
			{
				"functionDeclarations": [
					{
						"name": "read",
						"description": "Read a file",
						"parametersJsonSchema": {"type": "object"},
					}
				]
			}
		],
		"generationConfig": {"temperature": 0, "maxOutputTokens": 8},
	}


async def test_a_param_goes_where_the_api_reads_it():
	params = {
		"topP": 0.5,
		"safetySettings": [{"category": "HARM_CATEGORY_HARASSMENT", "threshold": "BLOCK_NONE"}],
		"generationConfig": {"seed": 7},
	}
	payload = await _payload({"params": params}, system_prompt="")

	assert payload == {
		"contents": [{"role": "user", "parts": [{"text": "hi"}]}],
		"safetySettings": [{"category": "HARM_CATEGORY_HARASSMENT", "threshold": "BLOCK_NONE"}],
		"generationConfig": {"topP": 0.5, "seed": 7},
	}


@pytest.mark.parametrize(
	"facts, effort, expected",
	[
		(LEVELS, "medium", {"includeThoughts": True, "thinkingLevel": "medium"}),
		# a level the model lacks: the next one up, else the next one down
		(LEVELS, "minimal", {"includeThoughts": True, "thinkingLevel": "low"}),
		(LEVELS, "max", {"includeThoughts": True, "thinkingLevel": "high"}),
		# a model with levels cannot stop thinking
		(LEVELS, "off", {"thinkingLevel": "low"}),
		# no level asked: the model's own, with the thinking shown
		(LEVELS, None, {"includeThoughts": True}),
		(FLASH_25, "minimal", {"includeThoughts": True, "thinkingBudget": 128}),
		(FLASH_25, "low", {"includeThoughts": True, "thinkingBudget": 2048}),
		(FLASH_25, "medium", {"includeThoughts": True, "thinkingBudget": 8192}),
		(FLASH_25, "high", {"includeThoughts": True, "thinkingBudget": 24576}),
		(FLASH_25, "max", {"includeThoughts": True, "thinkingBudget": 24576}),
		(FLASH_25, "off", {"thinkingBudget": 0}),
		(PRO_25, "high", {"includeThoughts": True, "thinkingBudget": 32768}),
		# it cannot stop thinking: its smallest budget
		(PRO_25, "off", {"thinkingBudget": 128}),
		(TOGGLE, "high", {"includeThoughts": True, "thinkingBudget": -1}),
		(TOGGLE, "off", {"thinkingBudget": 0}),
		(PLAIN, "high", None),
		(PLAIN, None, None),
		# a model that is not in the bundled list gets a level every newer Gemini has
		(None, "medium", {"includeThoughts": True, "thinkingLevel": "medium"}),
		(None, "minimal", {"includeThoughts": True, "thinkingLevel": "low"}),
		(None, "xhigh", {"includeThoughts": True, "thinkingLevel": "high"}),
		(None, "max", {"includeThoughts": True, "thinkingLevel": "high"}),
		(None, "off", None),
		(None, None, None),
		# and so does one that thinks without listing how, its thinking shown when no level is asked
		(UNLISTED_LEVELS, "max", {"includeThoughts": True, "thinkingLevel": "high"}),
		(UNLISTED_LEVELS, "off", None),
		(UNLISTED_LEVELS, None, {"includeThoughts": True}),
		(LEVELS, "loud", {"includeThoughts": True}),
	],
)
async def test_a_thinking_level_is_sent_in_the_fields_the_model_takes(facts, effort, expected):
	params = {"reasoning_effort": effort} if effort else {}
	payload = await _payload({"facts": facts, "params": params}, system_prompt="")

	assert payload.get("generationConfig", {}).get("thinkingConfig") == expected
	assert "reasoning_effort" not in json.dumps(payload)


async def test_a_thinking_budget_takes_at_most_half_of_the_output_cap():
	async def budget(facts, cap):
		params = {"reasoning_effort": "high"}
		payload = await _payload({"facts": facts, "params": params}, max_output_tokens=cap)
		return payload["generationConfig"]["thinkingConfig"]["thinkingBudget"]

	assert await budget(FLASH_25, 1000) == 500
	assert await budget(FLASH_25, 100_000) == 24576
	# never under the model's smallest
	assert await budget(PRO_25, 100) == 128


async def test_thinking_fields_set_in_the_params_stand():
	for params in (
		{"reasoning_effort": "high", "thinkingConfig": {"thinkingBudget": 99}},
		{"reasoning_effort": "high", "generationConfig": {"thinkingConfig": {"thinkingBudget": 99}}},
	):
		payload = await _payload({"facts": LEVELS, "params": params})

		assert payload["generationConfig"] == {"thinkingConfig": {"thinkingBudget": 99}}


async def test_the_stream_becomes_ordered_blocks_with_their_signatures():
	body = _sse(
		{
			"responseId": "r1",
			"modelVersion": "gemini-3-pro-001",
			**_parts({"text": "Let me ", "thought": True}),
		},
		_parts({"text": "think.", "thought": True, "thoughtSignature": "c2lnMQ=="}),
		_parts({"text": "Hel"}),
		_parts({"text": "lo"}, {"text": "", "thoughtSignature": "c2lnMg=="}),
		{
			**_parts(finishReason="STOP"),
			"usageMetadata": {
				"promptTokenCount": 1000,
				"cachedContentTokenCount": 400,
				"candidatesTokenCount": 20,
				"thoughtsTokenCount": 80,
			},
		},
	)
	events = await _collect(_model(body, facts=LEVELS))

	assert [
		(event.type, getattr(event, "text", None) or getattr(event, "thinking", None)) for event in events
	] == [
		("thinking_delta", "Let me "),
		("thinking_delta", "think."),
		("text_delta", "Hel"),
		("text_delta", "lo"),
		("assistant_message", "Hello"),
		("usage", None),
	]
	message, usage = events[-2:]
	assert message.content == [
		ThinkingContent(thinking="Let me think.", thinking_signature="c2lnMQ=="),
		TextContent(text="Hello", provider_state={"thought_signature": "c2lnMg=="}),
	]
	assert (message.api, message.provider, message.model) == ("gemini", "gemini", "gemini/gemini-3-pro")
	assert (message.response_id, message.response_model, message.stop_reason) == (
		"r1",
		"gemini-3-pro-001",
		"stop",
	)
	# the input holds the cached tokens, the output holds the thinking
	assert (usage.input_tokens, usage.cache_read_tokens, usage.output_tokens) == (1000, 400, 100)
	assert usage.cost == pytest.approx((600 * 2 + 400 * 0.2 + 100 * 12) / 1_000_000)


async def test_a_block_with_only_a_signature_is_kept_and_an_empty_one_is_not():
	body = _sse(
		_parts({"text": "", "thought": True}),
		_parts({"text": ""}),
		_parts({"functionCall": {"name": "read", "args": {}, "id": "c1"}}),
		_parts({"text": "", "thoughtSignature": "c2ln"}, finishReason="STOP"),
	)
	message = (await _collect(_model(body)))[-2]

	assert message.content == [
		ToolCall(id="c1", name="read", arguments={}),
		TextContent(text="", provider_state={"thought_signature": "c2ln"}),
	]


async def test_tool_calls_arrive_whole_each_with_an_id_of_its_own():
	body = _sse(
		_parts({"text": "Reading."}),
		_parts(
			{"functionCall": {"name": "read", "args": {"path": "a"}, "id": "c1"}, "thoughtSignature": "c2ln"},
			{"functionCall": {"name": "read", "args": {"path": "b"}, "id": "c1"}},
		),
		_parts({"functionCall": {"name": "read"}}, finishReason="STOP"),
	)
	events = await _collect(_model(body), tool_display_templates={"read": "Read {path}"})

	message = events[-2]
	first, second, third = message.tool_calls
	assert (first.id, first.arguments, first.provider_state) == (
		"c1",
		{"path": "a"},
		{"thought_signature": "c2ln"},
	)
	assert (second.arguments, second.provider_state, third.arguments) == ({"path": "b"}, None, {})
	# a repeated id, or none, is replaced
	assert len({first.id, second.id, third.id}) == 3
	assert message.stop_reason == "tool_use"
	assert first.display is not None
	assert [event.type for event in events] == [
		"text_delta",
		"tool_call_started",
		"tool_call_display_ready",
		"tool_call_started",
		"tool_call_display_ready",
		"tool_call_started",
		"tool_call_display_ready",
		"assistant_message",
		"usage",
	]
	assert [event.id for event in events[1:7:2]] == [first.id, second.id, third.id]


async def test_no_live_events_when_the_request_does_not_stream():
	body = _sse(_parts({"text": "hi"}, {"functionCall": {"name": "read", "id": "c1"}}, finishReason="STOP"))
	events = await _collect(_model(body), stream=False)

	assert [event.type for event in events] == ["assistant_message", "usage"]


@pytest.mark.parametrize(
	"reason, stop_reason, error",
	[
		("MAX_TOKENS", "length", None),
		("CONTINUATION", "length", None),
		("SAFETY", "error", "The provider stopped the answer: SAFETY"),
		("RECITATION", "error", "The provider stopped the answer: RECITATION"),
	],
)
async def test_the_finish_reason_says_how_the_answer_ended(reason, stop_reason, error):
	call = {"functionCall": {"name": "read", "id": "c1"}}
	body = _sse(_parts({"text": "partial"}, call, finishReason=reason))
	message = (await _collect(_model(body)))[-2]

	# a truncated or refused turn never runs its calls
	assert (message.stop_reason, message.error_message) == (stop_reason, error)
	assert message.text == "partial"


async def test_a_refused_prompt_is_an_error_and_not_retried():
	calls = []

	def handler(request):
		calls.append(request)
		return httpx.Response(200, text=_sse({"promptFeedback": {"blockReason": "SAFETY"}}))

	message = (await _collect(_model(handler)))[-2]

	assert (message.stop_reason, message.error_message) == (
		"error",
		"The provider stopped the answer: prompt blocked (SAFETY)",
	)
	assert len(calls) == 1


async def test_a_malformed_answer_or_an_unfinished_stream_is_retried(monkeypatch):
	monkeypatch.setattr("flow_harness.model.retry._retry_delay_seconds", lambda error, index: 0)
	bodies = [
		_sse(_parts({"text": "Calling"}, finishReason="MALFORMED_FUNCTION_CALL")),
		# `FINISH_REASON_UNSPECIFIED` is no finish reason
		_sse(_parts({"text": "Hel"}, finishReason="FINISH_REASON_UNSPECIFIED")),
		_sse(_parts({"text": "Hello"}, finishReason="STOP")),
	]

	def handler(request):
		return httpx.Response(200, text=bodies.pop(0))

	events = await _collect(_model(handler))

	assert [event.type for event in events] == [
		"retry",
		"retry",
		"text_delta",
		"retry",
		"retry",
		"text_delta",
		"assistant_message",
		"usage",
	]
	assert events[-2].text == "Hello"


async def test_an_error_in_the_stream_or_in_the_response_is_typed(monkeypatch):
	monkeypatch.setattr("flow_harness.model.retry._retry_delay_seconds", lambda error, index: 0)
	error = {"error": {"code": 400, "message": "API key not valid", "status": "INVALID_ARGUMENT"}}
	for response in (httpx.Response(400, json=error), httpx.Response(200, text=_sse(error))):
		with pytest.raises(ProviderError) as raised:
			await _collect(_model(lambda request, response=response: response))

		assert "API key not valid" in raised.value.detail
		assert raised.value.provider == "gemini"


def test_a_model_reads_its_own_blocks_back_with_their_signatures():
	turn = _said(
		ThinkingContent(thinking="Plan.", thinking_signature="c2lnMQ=="),
		ThinkingContent(thinking="", thinking_signature=None),
		TextContent(text="Reading."),
		TextContent(text="", provider_state={"thought_signature": "c2lnMg=="}),
		TextContent(text=" "),
		ToolCall(
			id="c1", name="read", arguments={"path": "a"}, provider_state={"thought_signature": "c2lnMw=="}
		),
		ToolCall(id="c2", name="read", arguments={"path": "b"}),
	)

	assert _contents([UserMessage(content="hi"), turn])[1] == {
		"role": "model",
		"parts": [
			{"text": "Plan.", "thought": True, "thoughtSignature": "c2lnMQ=="},
			{"text": "Reading."},
			{"text": "", "thoughtSignature": "c2lnMg=="},
			{
				"functionCall": {"name": "read", "args": {"path": "a"}, "id": "c1"},
				"thoughtSignature": "c2lnMw==",
			},
			# of the calls made at once only the first is signed
			{"functionCall": {"name": "read", "args": {"path": "b"}, "id": "c2"}},
		],
	}


@pytest.mark.parametrize(
	"other",
	[
		{"model": "gemini/gemini-4-neon"},
		{"model": "vertex/gemini-3-pro"},
		{"api": "chat_completions"},
	],
)
def test_another_models_thinking_is_plain_text_and_its_signatures_stay_behind(other):
	turn = _said(
		ThinkingContent(thinking="Plan.", thinking_signature="c2lnMQ=="),
		ThinkingContent(thinking="hidden", thinking_signature="c2lnMQ==", redacted=True),
		TextContent(text="Reading.", provider_state={"thought_signature": "c2lnMg=="}),
		TextContent(text="", provider_state={"thought_signature": "c2lnMg=="}),
		ToolCall(id="toolu_1|x", name="read", arguments={}, provider_state={"thought_signature": "c2lnMw=="}),
		ToolCall(id="c2", name="read", arguments={}),
		**other,
	)
	result = ToolResult(tool_call_id="toolu_1|x", name="read", content="A")

	contents = _contents([UserMessage(content="hi"), turn, result])

	assert contents[1:] == [
		{
			"role": "model",
			"parts": [
				{"text": "Plan."},
				{"text": "Reading."},
				# the first call of a turn must be signed: this is what Google documents for one that is not
				{
					"functionCall": {"name": "read", "args": {}, "id": "toolu_1_x"},
					"thoughtSignature": "skip_thought_signature_validator",
				},
				{"functionCall": {"name": "read", "args": {}, "id": "c2"}},
			],
		},
		{
			"role": "user",
			"parts": [{"functionResponse": {"name": "read", "response": {"output": "A"}, "id": "toolu_1_x"}}],
		},
	]


def test_the_results_of_one_turn_are_one_user_turn_with_their_images_inside():
	turn = _said(ToolCall(id="c1", name="shot", arguments={}), ToolCall(id="c2", name="read", arguments={}))
	messages = [
		UserMessage(content="hi"),
		turn,
		ToolResult(tool_call_id="c1", name="shot", content="saved", attachments=[IMAGE]),
		ToolResult(tool_call_id="c2", name="read", content="no such file", is_error=True),
		UserMessage(content="go on"),
	]

	assert _contents(messages)[2:] == [
		{
			"role": "user",
			"parts": [
				{
					"functionResponse": {
						"name": "shot",
						"response": {"output": "saved"},
						"id": "c1",
						"parts": [{"inlineData": {"mimeType": "image/jpeg", "data": "+/8="}}],
					}
				},
				{"functionResponse": {"name": "read", "response": {"error": "no such file"}, "id": "c2"}},
			],
		},
		# what the user says next is a turn of its own
		{"role": "user", "parts": [{"text": "go on"}]},
	]


def test_an_older_gemini_gets_no_call_ids_and_tool_images_after_the_results():
	turn = _said(
		ToolCall(id="c1", name="shot", arguments={}),
		ToolCall(id="c2", name="read", arguments={}),
		model="gemini/gemini-2.5-flash",
	)
	messages = [
		UserMessage(content="hi"),
		turn,
		ToolResult(tool_call_id="c1", name="shot", content="saved", attachments=[IMAGE]),
		ToolResult(tool_call_id="c2", name="read", content="B"),
	]

	assert _contents(messages, "gemini-2.5-flash")[1:] == [
		{
			"role": "model",
			"parts": [
				{
					"functionCall": {"name": "shot", "args": {}},
					"thoughtSignature": "skip_thought_signature_validator",
				},
				{"functionCall": {"name": "read", "args": {}}},
			],
		},
		{
			"role": "user",
			"parts": [
				{"functionResponse": {"name": "shot", "response": {"output": "saved"}}},
				{"functionResponse": {"name": "read", "response": {"output": "B"}}},
			],
		},
		{
			"role": "user",
			"parts": [
				{"text": "Images returned by the tool calls above:"},
				{"inlineData": {"mimeType": "image/jpeg", "data": "+/8="}},
			],
		},
	]


def test_a_model_that_takes_no_images_is_told_so():
	facts = ModelFacts(context_window=1, max_output_tokens=1, supports_images=False, prices={})
	messages = [
		UserMessage(content=[TextContent(text="look"), IMAGE]),
		_said(ToolCall(id="c1", name="shot", arguments={})),
		ToolResult(tool_call_id="c1", name="shot", content="saved", attachments=[IMAGE]),
	]

	contents = _contents(messages, facts=facts)

	assert "inlineData" not in json.dumps(contents)
	assert "image contents unavailable" in contents[0]["parts"][0]["text"]
	assert "image contents unavailable" in contents[2]["parts"][0]["functionResponse"]["response"]["output"]


def test_a_user_turn_carries_its_images_and_an_empty_one_is_left_out():
	messages = [
		UserMessage(content=""),
		UserMessage(content=[IMAGE]),
		UserMessage(content=[TextContent(text="look"), IMAGE]),
	]
	image = {"inlineData": {"mimeType": "image/jpeg", "data": "+/8="}}

	assert _contents(messages) == [
		{"role": "user", "parts": [image]},
		{"role": "user", "parts": [{"text": "look"}, image]},
	]


def test_a_failed_turn_and_its_results_are_left_out():
	messages = [
		UserMessage(content="hi"),
		_said(ToolCall(id="c1", name="read", arguments={}), stop_reason="error"),
		ToolResult(tool_call_id="c1", name="read", content="A"),
		_said(TextContent(text="half"), stop_reason="aborted"),
		_said(TextContent(text=" ")),
		UserMessage(content="again"),
	]

	assert _contents(messages) == [
		{"role": "user", "parts": [{"text": "hi"}]},
		{"role": "user", "parts": [{"text": "again"}]},
	]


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

	contents = _contents(messages)

	assert [turn["role"] for turn in contents] == ["user", "user", "model", "user"]
	assert contents[-1]["parts"][0]["functionResponse"]["response"] == {"output": "A"}


async def test_params_of_the_request_stay_out_of_the_generation_config():
	sent = []

	def handler(request):
		sent.append(request)
		return httpx.Response(200, text=_sse(_parts({"text": "ok"}), STOP))

	params = {
		"toolConfig": {"functionCallingConfig": {"mode": "ANY"}},
		"cachedContent": "cachedContents/1",
		"serviceTier": "flex",
		"seed": 1,
		"maxOutputTokens": 99,
		"generationConfig": {"seed": 7},
	}
	model = _model(handler, params=params, headers={"x-extra": "1"})
	await _collect(model, system_prompt="", max_output_tokens=8)

	assert sent[0].headers["x-extra"] == "1"
	assert sent[0].headers["x-goog-api-key"] == "key"
	assert json.loads(sent[0].content) == {
		"contents": [{"role": "user", "parts": [{"text": "hi"}]}],
		"toolConfig": {"functionCallingConfig": {"mode": "ANY"}},
		"cachedContent": "cachedContents/1",
		"serviceTier": "flex",
		# the request's own cap, and the `generationConfig` given, win
		"generationConfig": {"seed": 7, "maxOutputTokens": 8},
	}


async def test_a_budget_stays_within_what_the_model_takes_and_an_unlisted_old_gemini_gets_none():
	small = _facts({"type": "budget_tokens", "min": 0, "max": 1000})
	payload = await _payload({"facts": small, "params": {"reasoning_effort": "low"}})
	assert payload["generationConfig"]["thinkingConfig"]["thinkingBudget"] == 1000

	for unprefixed_model_id in ("gemini-2.0-flash", "gemini-1.5-pro", "gemini-live-2.5-flash-preview"):
		payload = await _payload(
			{"unprefixed_model_id": unprefixed_model_id, "params": {"reasoning_effort": "high"}}
		)
		assert "generationConfig" not in payload


async def test_signatures_usage_and_ids_as_the_stream_gives_them():
	body = _sse(
		{
			"modelVersion": "gemini-3-pro",
			"usageMetadata": {"promptTokenCount": 5},
			**_parts({"text": "a", "thought": True, "thoughtSignature": "c2lnMQ=="}),
		},
		_parts({"text": "b", "thought": True}),
		_parts({"text": "c", "thoughtSignature": "c2lnMg=="}),
		_parts({"functionCall": {"name": "read", "args": ["x"], "id": "c1"}}),
		{**_parts(finishReason="STOP"), "usageMetadata": {"promptTokenCount": 9}},
	)
	message, usage = (await _collect(_model(body)))[-2:]

	assert message.content == [
		# a part without a signature does not take away the one the block has
		ThinkingContent(thinking="ab", thinking_signature="c2lnMQ=="),
		TextContent(text="c", provider_state={"thought_signature": "c2lnMg=="}),
		# arguments that are not an object are none
		ToolCall(id="c1", name="read", arguments={}),
	]
	assert message.response_model is None  # the model that was asked
	assert usage.input_tokens == 9  # the last count


@pytest.mark.parametrize("reason", ["MALFORMED_FUNCTION_CALL", "MALFORMED_RESPONSE", "UNEXPECTED_TOOL_CALL"])
async def test_each_malformed_answer_is_retried(reason, monkeypatch):
	monkeypatch.setattr("flow_harness.model.retry._retry_delay_seconds", lambda error, index: 0)
	bodies = [_sse(_parts(finishReason=reason)), _sse(_parts({"text": "ok"}, finishReason="STOP"))]
	events = await _collect(_model(lambda request: httpx.Response(200, text=bodies.pop(0))))

	assert [event.type for event in events] == ["retry", "retry", "text_delta", "assistant_message", "usage"]


async def test_feedback_on_the_prompt_does_not_replace_the_finish_reason():
	body = _sse({**_parts({"text": "ok"}, finishReason="STOP"), "promptFeedback": {"blockReason": "OTHER"}})
	message = (await _collect(_model(body)))[-2]

	assert (message.stop_reason, message.text) == ("stop", "ok")


async def test_a_cancelled_turn_keeps_what_had_arrived():
	cancellation = asyncio.Event()

	async def stream():
		yield _sse(_parts({"text": "Hel"})).encode()
		cancellation.set()
		await asyncio.sleep(5)

	model = _model(lambda request: httpx.Response(200, content=stream()))
	message = (await _collect(model, cancellation=cancellation))[-2]

	assert (message.stop_reason, message.text) == ("aborted", "Hel")


def test_an_older_geminis_tool_images_follow_their_own_results():
	def turn(call_id):
		return _said(ToolCall(id=call_id, name="shot", arguments={}), model="gemini/gemini-2.5-flash")

	messages = [
		UserMessage(content="hi"),
		turn("c1"),
		ToolResult(tool_call_id="c1", name="shot", content="one", attachments=[IMAGE]),
		turn("c2"),
		ToolResult(tool_call_id="c2", name="shot", content="two"),
	]

	contents = _contents(messages, "gemini-2.5-flash")

	assert [(turn["role"], next(iter(turn["parts"][0]))) for turn in contents] == [
		("user", "text"),
		("model", "functionCall"),
		("user", "functionResponse"),
		("user", "text"),  # the images of the first results
		("model", "functionCall"),
		("user", "functionResponse"),
	]


def test_a_result_does_not_join_what_the_user_said():
	messages = [UserMessage(content="hi"), ToolResult(tool_call_id="c1", name="read", content="A")]

	assert [len(turn["parts"]) for turn in _contents(messages)] == [1, 1]


@pytest.mark.parametrize(
	"unprefixed_model_id, with_ids",
	[
		("gemini-1.5-pro", False),
		("gemini-2.0-flash", False),
		("gemini-2.5-flash-lite", False),
		("gemini-live-2.5-flash-preview", False),
		("gemini-2", False),
		("Gemini-2.5-Flash", False),
		("models/gemini-2.5-flash", False),
		("gemini-3-flash-preview", True),
		("gemini-10-pro", True),
		("gemini-21-pro", True),
		("gemini-flash-latest", True),
		("gemma-4-31b-it", True),
	],
)
def test_only_gemini_1_and_2_go_without_call_ids(unprefixed_model_id, with_ids):
	turn = _said(ToolCall(id="c" * 70 + "|", name="read", arguments={}))

	call = _contents([UserMessage(content="hi"), turn], unprefixed_model_id)[1]["parts"][0]["functionCall"]

	# an id is cut to what Gemini takes
	assert call.get("id") == ("c" * 64 if with_ids else None)


async def test_an_error_in_the_stream_is_retried_when_its_code_says_so(monkeypatch):
	monkeypatch.setattr("flow_harness.model.retry._retry_delay_seconds", lambda error, index: 0)
	error = {"error": {"code": 429, "message": "Resource has been exhausted", "status": "RESOURCE_EXHAUSTED"}}
	bodies = [_sse(_parts({"text": "Hel"}), error), _sse(_parts({"text": "Hello"}, finishReason="STOP"))]
	events = await _collect(_model(lambda request: httpx.Response(200, text=bodies.pop(0))))

	assert [(event.type, getattr(event, "kind", None)) for event in events[:3]] == [
		("text_delta", None),
		("retry", "rate_limit"),
		("retry", None),
	]
	assert events[-2].text == "Hello"


async def test_an_error_in_the_stream_that_a_retry_cannot_mend_is_raised_once():
	calls = []

	def handler(request):
		calls.append(request)
		error = {"error": {"code": 400, "message": "Unknown name", "status": "INVALID_ARGUMENT"}}
		return httpx.Response(200, text=_sse(error))

	with pytest.raises(ProviderError) as raised:
		await _collect(_model(handler))

	assert (raised.value.kind, raised.value.status_code, len(calls)) == ("invalid_request", 400, 1)
