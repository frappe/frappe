"""Flow's own client for OpenAI's Responses API. The Codex provider runs on it: its tests
(test_codex.py) cover the stream's text, thinking and tool calls."""

import asyncio
import json

import httpx
import pytest

from flow_harness.events import (
	AssistantMessage,
	TextContent,
	ThinkingContent,
	ToolCall,
	ToolResult,
	UserMessage,
)
from flow_harness.model import ModelRequest, ProviderError
from flow_harness.model.catalog import ModelFacts
from flow_harness.model.provider_apis.responses import ResponsesModel, _responses_input

THINKS = ModelFacts(
	context_window=272_000,
	max_output_tokens=128_000,
	supports_images=True,
	prices={"input": 2, "output": 10, "cache_read": 0.2},
	thinking=[{"type": "effort", "values": ["none", "low", "medium", "high"]}],
)
NO_STOP = ModelFacts(
	context_window=272_000,
	max_output_tokens=128_000,
	supports_images=True,
	prices={},
	thinking=[{"type": "effort", "values": ["low", "medium", "high"]}],
)
UNLISTED_LEVELS = ModelFacts(
	context_window=None, max_output_tokens=None, supports_images=True, prices={}, thinking=[]
)
PLAIN = ModelFacts(context_window=128_000, max_output_tokens=16_000, supports_images=True, prices={})
COMPLETED = {"type": "response.completed", "response": {"id": "resp_1", "model": "gpt-x"}}
TOOL = {"type": "function", "function": {"name": "read", "description": "", "parameters": {"type": "object"}}}


def _sse(*events: dict) -> str:
	return "".join(f"event: {event['type']}\ndata: {json.dumps(event)}\n\n" for event in events)


def _text(delta: str) -> dict:
	return {"type": "response.output_text.delta", "item_id": "msg_1", "delta": delta}


def _answer(text: str = "ok") -> str:
	return _sse(_text(text), COMPLETED)


def _model(handler, **kwargs) -> ResponsesModel:
	"""A model whose provider is `handler`, or always answers with the body given."""
	if not callable(handler):
		body = handler

		def handler(request):
			return httpx.Response(200, text=body)

	return ResponsesModel(
		"openai/gpt-x",
		provider="openai",
		unprefixed_model_id="gpt-x",
		api_base="https://api.example.com/v1/",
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
		return httpx.Response(200, text=_answer())

	await _collect(_model(handler, **model_kwargs), **request)
	return sent[0]


async def test_sends_one_streamed_request_in_the_apis_words():
	sent = []

	def handler(request):
		sent.append(request)
		return httpx.Response(200, text=_answer())

	model = _model(handler, facts=PLAIN, params={"temperature": 0, "timeout": 30})
	await _collect(model, system_prompt="be useful", tools=[TOOL], max_output_tokens=8)

	request = sent[0]
	assert str(request.url) == "https://api.example.com/v1/responses"
	assert request.headers["authorization"] == "Bearer key"
	assert json.loads(request.content) == {
		"model": "gpt-x",
		# the system prompt leads the input
		"input": [
			{"role": "developer", "content": "be useful"},
			{"role": "user", "content": [{"type": "input_text", "text": "hi"}]},
		],
		"store": False,
		"temperature": 0,
		"stream": True,
		"tools": [
			{
				"type": "function",
				"name": "read",
				"description": "",
				"parameters": {"type": "object"},
				"strict": False,
			}
		],
		"max_output_tokens": 16,  # the smallest cap the API takes
	}


async def test_a_thinking_level_goes_out_at_one_the_model_has():
	summarized = {"summary": "auto"}
	encrypted = ["reasoning.encrypted_content"]
	cases = [
		# (facts, params, reasoning, include)
		(THINKS, {"reasoning_effort": "medium"}, {"effort": "medium", **summarized}, encrypted),
		# the next level up, else the next one down
		(THINKS, {"reasoning_effort": "minimal"}, {"effort": "low", **summarized}, encrypted),
		(THINKS, {"reasoning_effort": "max"}, {"effort": "high", **summarized}, encrypted),
		(THINKS, {"reasoning_effort": "off"}, {"effort": "none"}, encrypted),
		# no level: the model's own, and its reasoning items still come back encrypted
		(THINKS, {}, None, encrypted),
		# a model that does not think takes neither field
		(PLAIN, {"reasoning_effort": "high"}, None, None),
		(PLAIN, {"reasoning_effort": "off"}, None, None),
		(PLAIN, {}, None, None),
		# a model that cannot stop thinking gets its lowest level
		(NO_STOP, {"reasoning_effort": "off"}, {"effort": "low"}, encrypted),
		# a model the list does not know gets the level as asked
		(None, {"reasoning_effort": "xhigh"}, {"effort": "xhigh", **summarized}, encrypted),
		# and so does one that thinks without listing its levels
		(UNLISTED_LEVELS, {"reasoning_effort": "xhigh"}, {"effort": "xhigh", **summarized}, encrypted),
		(UNLISTED_LEVELS, {"reasoning_effort": "off"}, None, None),
		(None, {"reasoning_effort": "off"}, None, None),
		(None, {}, None, None),
		# a value that is no level of Flow's goes as written
		(THINKS, {"reasoning_effort": "none"}, {"effort": "none"}, encrypted),
		# `reasoning` set in the params stands as it is, and so does `include`
		(THINKS, {"reasoning_effort": "low", "reasoning": {"effort": "high"}}, {"effort": "high"}, encrypted),
		(None, {"reasoning": {"effort": "low"}, "include": []}, {"effort": "low"}, []),
	]
	for facts, params, reasoning, include in cases:
		payload = await _payload({"facts": facts, "params": params})

		assert payload.get("reasoning") == reasoning, params
		assert payload.get("include") == include, params
		assert "reasoning_effort" not in payload


def test_a_turns_item_ids_go_back_with_its_reasoning_or_not_at_all():
	model = _model("")
	reasoning = {"type": "reasoning", "id": "rs_1", "summary": [], "encrypted_content": "opaque"}

	def turn(*thinking: ThinkingContent) -> AssistantMessage:
		return AssistantMessage(
			content=[
				*thinking,
				TextContent(text="working", provider_state={"id": "msg_abc", "phase": "commentary"}),
				ToolCall(id="call_1", name="read", arguments={}, provider_state={"item_id": "fc_1"}),
			],
			api=model.api,
			provider=model.provider,
			model=model.model,
		)

	def replayed(message: AssistantMessage) -> list[dict]:
		return _responses_input(
			[message, ToolResult(tool_call_id="call_1", name="read", content="ok")], model
		)

	def text(value: str, item_id: str) -> dict:
		return {
			"type": "message",
			"role": "assistant",
			"content": [{"type": "output_text", "text": value, "annotations": []}],
			"status": "completed",
			"id": item_id,
		}

	call = {
		"type": "function_call",
		"call_id": "call_1",
		"name": "read",
		"arguments": "{}",
		"status": "completed",
	}
	result = {"type": "function_call_output", "call_id": "call_1", "output": "ok"}

	readable = ThinkingContent(thinking="plan", provider_state={"item": reasoning})
	with_ids = [{**text("working", "msg_abc"), "phase": "commentary"}, {**call, "id": "fc_1"}, result]
	assert replayed(turn(readable)) == [reasoning, *with_ids]
	assert replayed(turn()) == with_ids  # a turn without thinking
	# nothing is stored at the provider, so a reasoning item without its encrypted content cannot
	# go back, and neither can the ids the API ties to it, nor the turn's other reasoning items
	plain = {"type": "reasoning", "id": "rs_2", "summary": []}
	unreadable = ThinkingContent(thinking="plan", provider_state={"item": plain})
	for thinking in ([unreadable], [readable, unreadable]):
		assert replayed(turn(*thinking)) == [text("working", "msg_0"), call, result]
	# a turn written by another model, provider or API goes back the same way, its thinking as text
	theirs = [text("plan", "msg_0"), text("working", "msg_1"), call, result]
	for other in ({"model": "openai/gpt-old"}, {"provider": "azure"}, {"api": "openai-codex-responses"}):
		assert replayed(turn(readable).model_copy(update=other)) == theirs, other


def test_a_failed_turn_and_the_results_answering_it_do_not_go_back():
	model = _model("")
	for stop_reason in ("error", "aborted"):
		failed = AssistantMessage(
			content=[ToolCall(id="call_1", name="read", arguments={})],
			api=model.api,
			provider=model.provider,
			model=model.model,
			stop_reason=stop_reason,
		)
		answer = ToolResult(tool_call_id="call_1", name="read", content="interrupted", is_error=True)

		assert _responses_input([failed, answer], model) == [], stop_reason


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

	items = _responses_input(messages, _model(""))

	assert [item.get("type") or item["role"] for item in items] == [
		"user",
		"user",
		"function_call",
		"function_call_output",
	]
	assert items[-1]["output"] == "A"


async def test_encrypted_reasoning_sent_only_in_the_finished_response_is_kept():
	# as Azure does
	reasoning = {"type": "reasoning", "id": "rs_1", "summary": []}
	sealed = {**reasoning, "encrypted_content": "opaque"}
	done = {"type": "response.output_item.done", "item": reasoning}
	completed = {"type": "response.completed", "response": {"id": "resp_1", "output": [sealed]}}

	message = (await _collect(_model(_sse(done, _text("ok"), completed))))[-2]

	assert message.content[0].provider_state == {"item": sealed}


async def test_the_response_says_how_the_turn_stopped():
	def incomplete(reason: str | None) -> dict:
		details = {"incomplete_details": {"reason": reason}} if reason else {}
		return {"type": "response.incomplete", "response": {"id": "resp_1", **details}}

	call = {
		"type": "response.output_item.done",
		"item": {
			"type": "function_call",
			"id": "fc_1",
			"call_id": "call_1",
			"name": "read",
			"arguments": "{}",
		},
	}
	cases = [
		([_text("ok"), COMPLETED], "stop", None),
		([_text("ok"), {"type": "response.done", "response": {}}], "stop", None),  # Codex's name for it
		([call, COMPLETED], "tool_use", None),
		([_text("ok"), incomplete("max_output_tokens")], "length", None),
		# a call that may be cut short is not run
		([call, incomplete("max_output_tokens")], "length", None),
		([_text("ok"), incomplete(None)], "length", None),
		(
			[_text("ok"), incomplete("content_filter")],
			"error",
			"The provider stopped the answer: content_filter",
		),
	]
	for events, stop_reason, error_message in cases:
		message = (await _collect(_model(_sse(*events))))[-2]

		assert (message.stop_reason, message.error_message) == (stop_reason, error_message)


async def test_a_refusal_is_the_answers_text():
	refusal = {"type": "refusal", "refusal": "I can't help with that."}
	streamed = [
		{"type": "response.output_item.added", "item": {"type": "message", "id": "msg_1", "content": []}},
		{"type": "response.refusal.delta", "item_id": "msg_1", "delta": "I can't help "},
		{"type": "response.refusal.delta", "item_id": "msg_1", "delta": "with that."},
		{
			"type": "response.output_item.done",
			"item": {"type": "message", "id": "msg_1", "content": [refusal]},
		},
		COMPLETED,
	]
	events = await _collect(_model(_sse(*streamed)))
	assert [event.type for event in events] == ["text_delta", "text_delta", "assistant_message", "usage"]
	assert events[-2].text == "I can't help with that."

	# and when only the finished item carries it
	events = await _collect(_model(_sse(streamed[3], COMPLETED)))
	assert events[-2].text == "I can't help with that."


async def test_usage_counts_the_cached_tokens_and_prices_the_call():
	usage = {
		"input_tokens": 1_000,
		"output_tokens": 100,
		"input_tokens_details": {"cached_tokens": 600, "cache_write_tokens": 100},
		"output_tokens_details": {"reasoning_tokens": 40},
	}
	done = {"type": "response.completed", "response": {"id": "resp_1", "model": "gpt-x-2026", "usage": usage}}
	events = await _collect(_model(_sse(_text("ok"), done), facts=THINKS))

	message, counted = events[-2:]
	assert (message.response_id, message.response_model, message.api) == ("resp_1", "gpt-x-2026", "responses")
	assert (counted.input_tokens, counted.output_tokens) == (1_000, 100)
	assert (counted.cache_read_tokens, counted.cache_write_tokens) == (600, 100)
	# 300 fresh and 100 written at $2, 600 read at $0.2, 100 out at $10, per million
	assert counted.cost == pytest.approx((400 * 2 + 600 * 0.2 + 100 * 10) / 1_000_000)


async def test_stops_reading_at_the_event_that_ends_the_answer():
	class Open(httpx.AsyncByteStream):
		"""Sends the whole answer, then leaves the connection open."""

		closed = False

		async def __aiter__(self):
			yield _answer().encode()
			await asyncio.Event().wait()

		async def aclose(self):
			self.closed = True

	body = Open()
	events = await _collect(_model(lambda request: httpx.Response(200, stream=body)))

	assert [event.type for event in events] == ["text_delta", "assistant_message", "usage"]
	assert body.closed


async def test_a_failure_inside_the_stream_is_typed_and_retried(monkeypatch):
	monkeypatch.setattr("flow_harness.model.retry._RETRY_BASE_DELAY_SECONDS", 0)
	failed = {
		"type": "response.failed",
		"response": {"error": {"code": "server_error", "message": "try again"}},
	}
	limited = {"type": "error", "code": "rate_limit_exceeded", "message": "Rate limit reached"}
	too_long = {
		"type": "response.failed",
		"response": {
			"error": {"code": "context_length_exceeded", "message": "Your input exceeds the context window"}
		},
	}
	cases = [
		# (the first attempt's body, kind, attempts)
		(_sse(_text("par"), failed), "overloaded", 2),
		(_sse(limited), "rate_limit", 2),
		# an answer the provider never finished is not kept as one
		(_sse(_text("par")), "transport", 2),
		(_sse(too_long), "context_overflow", 1),
	]
	for body, kind, expected in cases:
		attempts = 0

		def handler(request):
			nonlocal attempts
			attempts += 1
			return httpx.Response(200, text=body if attempts == 1 else _answer())

		if expected == 1:
			with pytest.raises(ProviderError) as raised:
				await _collect(_model(handler))
			assert (raised.value.kind, raised.value.retryable) == (kind, False)
		else:
			events = await _collect(_model(handler))
			retries = [event for event in events if event.type == "retry"]
			assert [(retry.status, retry.kind) for retry in retries] == [
				("scheduled", kind),
				("started", None),
			]
			assert events[-2].text == "ok"
		assert attempts == expected, kind
