"""Flow's own client for the chat completions API."""

import asyncio
import json
import ssl
import subprocess
import sys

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
from flow_harness.model.provider_apis.chat_completions import ChatCompletionsModel, _openai_messages

FACTS = ModelFacts(
	context_window=272_000,
	max_output_tokens=128_000,
	supports_images=True,
	prices={"input": 2, "output": 10, "cache_read": 0.2},
)
USAGE = {"choices": [], "usage": {"prompt_tokens": 12, "completion_tokens": 4}}
IMAGE = AttachmentContent(id="a1", kind="image", name="shot.png", mime_type="image/png", size=3)
PICTURE = {"type": "image_url", "image_url": {"url": "data:image/png;base64,cG5n"}}


def _chunk(delta: dict, finish_reason: str | None = None) -> dict:
	return {
		"id": "resp_1",
		"model": "acme/gpt",
		"choices": [{"delta": delta, "finish_reason": finish_reason}],
	}


def _call(index: int, call_id: str | None = None, **function) -> dict:
	"""A chunk carrying one fragment of a tool call."""
	fragment = {"index": index, "function": function}
	if call_id:
		fragment["id"] = call_id
	return _chunk({"tool_calls": [fragment]})


def _sse(*chunks: dict, done: bool = True) -> str:
	lines = [f"data: {json.dumps(chunk)}" for chunk in chunks]
	return "\n\n".join([*lines, "data: [DONE]"] if done else lines) + "\n\n"


def _answer(text: str = "ok") -> str:
	return _sse(_chunk({"content": text}, "stop"), USAGE)


def _model(handler, **kwargs) -> ChatCompletionsModel:
	"""A model whose provider is `handler`, or always answers with the body given."""
	if not callable(handler):
		body = handler

		def handler(request):
			return httpx.Response(200, text=body)

	return ChatCompletionsModel(
		"grove/acme/gpt",
		provider="grove",
		model_id="acme/gpt",
		api_base="https://ai.example.com/openai/v1/",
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


class _Body(httpx.AsyncByteStream):
	"""A response body that sends `head`, then waits forever or fails with `end`."""

	def __init__(self, head: str = "", end: Exception | None = None):
		self.head = head.encode()
		self.end = end
		self.started = asyncio.Event()
		self.closed = asyncio.Event()

	async def __aiter__(self):
		if self.head:
			yield self.head
		self.started.set()
		if self.end:
			raise self.end
		await asyncio.Event().wait()

	async def aclose(self):
		self.closed.set()


def test_a_grove_chat_never_loads_litellm():
	script = """
import asyncio, json, sys, httpx
from flow_harness.events import UserMessage
from flow_harness.model import ModelRequest, get_model
from flow_harness.model.reasoning import reasoning_params

name = "grove/deepseek/deepseek-v4-pro"
sent = []

def handler(request):
	sent.append(json.loads(request.content))
	return httpx.Response(200, text=sys.argv[1])

model = get_model(name, api_key="k", api_base="https://ai.example.com", params=reasoning_params(name, "medium"))
model._client = httpx.AsyncClient(transport=httpx.MockTransport(handler))

async def run():
	return [event async for event in model.run(ModelRequest(messages=[UserMessage(content="hi")]))]

assert asyncio.run(run())[-2].text == "ok"
assert sent[0]["reasoning_effort"] == "high"  # the nearest level the model has
assert "litellm" not in sys.modules
"""
	subprocess.run([sys.executable, "-c", script, _answer()], check=True)


# --- the request -----------------------------------------------------------


async def test_sends_one_streamed_request_in_the_providers_words():
	sent = []

	def handler(request):
		sent.append(request)
		return httpx.Response(200, text=_answer())

	tools = [{"type": "function", "function": {"name": "bash", "parameters": {"type": "object"}}}]
	params = {"temperature": 0, "reasoning_effort": "high", "timeout": 300, "stream": False}
	model = _model(handler, headers={"X-Team": "a"}, params=params)
	await _collect(
		model,
		system_prompt="be brief",
		tools=tools,
		max_output_tokens=64,
		params={"reasoning_effort": "low"},
		stream=False,
	)

	request = sent[0]
	assert (request.method, str(request.url)) == ("POST", "https://ai.example.com/openai/v1/chat/completions")
	assert (request.headers["authorization"], request.headers["x-team"]) == ("Bearer key", "a")
	# the request's params win over the model's, and neither can turn the stream off
	assert json.loads(request.content) == {
		"model": "acme/gpt",
		"messages": [{"role": "system", "content": "be brief"}, {"role": "user", "content": "hi"}],
		"temperature": 0,
		"reasoning_effort": "low",
		"stream": True,
		"stream_options": {"include_usage": True},
		"tools": tools,
		"max_completion_tokens": 64,
	}
	# `timeout` is how long Flow waits, not a field of the request
	assert request.extensions["timeout"]["read"] == 300
	# and the request's params are gone on the next turn
	await _collect(model)
	assert json.loads(sent[1].content)["reasoning_effort"] == "high"
	assert sent[1].extensions["timeout"]["read"] == 300

	# nothing is sent that was not asked for
	bare = _model(handler)
	bare._api_key = None
	await _collect(bare)
	assert set(json.loads(sent[2].content)) == {"model", "messages", "stream", "stream_options"}
	assert "authorization" not in sent[2].headers
	assert sent[2].extensions["timeout"]["read"] == 120


async def test_a_thinking_level_goes_out_at_one_the_model_has():
	sent = []

	def handler(request):
		sent.append(json.loads(request.content))
		return httpx.Response(200, text=_answer())

	def facts(*options):
		return ModelFacts(
			context_window=1, max_output_tokens=None, supports_images=False, prices={}, thinking=options
		)

	async def thinking(effort, facts, model_id="acme/gpt", **kwargs):
		"""The thinking fields sent for a session at `effort`."""
		model = _model(handler, facts=facts, **kwargs)
		model._model_id = model_id
		await _collect(model, params={"reasoning_effort": effort})
		return {key: sent[-1][key] for key in ("reasoning_effort", "thinking") if key in sent[-1]}

	# a level the model lacks becomes the next one up, else the next one down
	deepseek = model_facts("deepseek/deepseek-v4-pro")
	for effort, level in (
		("minimal", "low"),
		("low", "low"),
		("medium", "high"),
		("high", "high"),
		("xhigh", "max"),
		("max", "max"),
	):
		assert await thinking(effort, deepseek) == {"reasoning_effort": level}, effort
	low_only = facts({"type": "effort", "values": ["low"]})
	assert await thinking("max", low_only) == {"reasoning_effort": "low"}
	# a model that does not think, or that has no levels, is sent none
	for known in (facts(), facts({"type": "toggle"})):
		assert await thinking("high", known) == {}
	# one the list does not know is sent the level as asked
	assert await thinking("minimal", None) == {"reasoning_effort": "minimal"}

	# "off" in the provider's own words, and only for a model the list says can stop thinking
	assert await thinking("off", model_facts("openai/gpt-6-luna")) == {"reasoning_effort": "none"}
	assert await thinking("off", deepseek, "deepseek/deepseek-v4-pro") == {"thinking": {"type": "disabled"}}
	for known, model_id in (
		(model_facts("openai/gpt-6.2-sol"), "openai/gpt-6.2-sol"),
		(low_only, "acme/gpt"),
		(facts({"type": "toggle"}), "acme/gpt"),  # the switch is DeepSeek's: no other model is sent it
		(facts(), "deepseek/plain"),
		(None, "deepseek/unlisted"),
	):
		assert await thinking("off", known, model_id) == {}, model_id

	# a value that is no level of Flow's goes as written
	assert await thinking("none", low_only) == {"reasoning_effort": "none"}
	# the session's level stands over the one in the model's params, the params' own fields over both
	assert await thinking("off", deepseek, "deepseek/x", params={"reasoning_effort": "max"}) == {
		"thinking": {"type": "disabled"}
	}
	own = {"thinking": {"type": "enabled"}}
	assert await thinking("off", deepseek, "deepseek/x", params=own) == own
	await _collect(_model(handler, facts=deepseek, params={"reasoning_effort": "medium"}))
	assert sent[-1]["reasoning_effort"] == "high"


async def test_follows_a_redirect_with_the_same_request():
	seen = []

	def handler(request):
		seen.append((request.method, request.url.path, request.headers["authorization"]))
		if len(seen) == 1:
			return httpx.Response(308, headers={"location": "/v2/chat/completions"})
		return httpx.Response(200, text=_answer())

	assert (await _collect(_model(handler)))[-2].text == "ok"
	assert seen[1] == ("POST", "/v2/chat/completions", "Bearer key")

	# an answer that is neither the stream nor an error body still fails under its status
	with pytest.raises(ProviderError) as raised:
		await _collect(_model(lambda request: httpx.Response(304)))
	assert raised.value.status_code == 304


async def test_closes_the_client_it_made_and_leaves_a_given_one_open(monkeypatch):
	given = _model(_answer())
	await _collect(given)
	assert not given._client.is_closed

	real, made, contexts = httpx.AsyncClient, [], []

	def client(verify):
		transport = httpx.MockTransport(lambda request: httpx.Response(200, text=_answer()))
		made.append(real(transport=transport))
		contexts.append(verify)
		return made[-1]

	monkeypatch.setattr(httpx, "AsyncClient", client)
	own = ChatCompletionsModel(
		"grove/acme/gpt", provider="grove", model_id="acme/gpt", api_base="https://ai.example.com"
	)
	for _turn in range(2):
		assert (await _collect(own))[-2].text == "ok"
	assert [client.is_closed for client in made] == [True, True]
	# each client loads the certificate bundle again unless they share one context
	assert isinstance(contexts[0], ssl.SSLContext) and contexts[0] is contexts[1]
	assert (contexts[0].verify_mode, contexts[0].check_hostname) == (ssl.CERT_REQUIRED, True)


def test_writes_the_transcript_as_messages():
	messages = [
		UserMessage(content=[TextContent(text="look"), IMAGE]),
		AssistantMessage(content=[ToolCall(id="c1", name="read", arguments={"path": "a"})]),
		ToolResult(tool_call_id="c1", name="read", content="done"),
		AssistantMessage(content=[]),  # an empty turn is left out
		AssistantMessage(content="hello"),
		UserMessage(content=[IMAGE]),
	]
	request = ModelRequest(messages=messages, system_prompt="s", resolve_attachment=lambda _id: b"png")

	assert _openai_messages(request, _model("", facts=FACTS)) == [
		{"role": "system", "content": "s"},
		{"role": "user", "content": [{"type": "text", "text": "look"}, PICTURE]},
		{
			"role": "assistant",
			"content": None,
			"tool_calls": [
				{"id": "c1", "type": "function", "function": {"name": "read", "arguments": '{"path": "a"}'}}
			],
		},
		{"role": "tool", "tool_call_id": "c1", "content": "done"},
		{"role": "assistant", "content": "hello"},
		{"role": "user", "content": [PICTURE]},
	]


def test_tool_images_follow_the_whole_batch_and_go_only_to_a_model_that_sees():
	calls = [ToolCall(id="c1", name="shot", arguments={}), ToolCall(id="c2", name="shot", arguments={})]
	messages = [
		AssistantMessage(content=calls),
		ToolResult(tool_call_id="c1", name="shot", content="one", attachments=[IMAGE]),
		# the transcript ends on the results when the loop asks for the next turn
		ToolResult(tool_call_id="c2", name="shot", content="two", attachments=[IMAGE]),
	]
	request = ModelRequest(messages=messages, resolve_attachment=lambda _id: b"png")

	# a tool message cannot carry images, and nothing may come between two of them
	wire = _openai_messages(request, _model("", facts=FACTS))
	assert [message["role"] for message in wire] == ["system", "assistant", "tool", "tool", "user"]
	preface = {"type": "text", "text": "Images returned by the tool calls above:"}
	assert wire[-1]["content"] == [preface, PICTURE, PICTURE]
	assert [call["id"] for call in wire[1]["tool_calls"]] == ["c1", "c2"]

	# the images stay with their batch, once, when the chat goes on
	later = [*messages, AssistantMessage(content="seen"), UserMessage(content="next")]
	longer = ModelRequest(messages=later, resolve_attachment=lambda _id: b"png")
	wire = _openai_messages(longer, _model("", facts=FACTS))
	assert [message["role"] for message in wire[2:]] == ["tool", "tool", "user", "assistant", "user"]
	assert (wire[4]["content"], wire[6]["content"]) == ([preface, PICTURE, PICTURE], "next")

	blind = ModelFacts(None, None, supports_images=False, prices={})
	wire = _openai_messages(request, _model("", facts=blind))
	assert [message["role"] for message in wire] == ["system", "assistant", "tool", "tool"]
	assert wire[2]["content"] == "one\n(image contents unavailable to the current model)"
	shown = [UserMessage(content=[TextContent(text="look"), IMAGE])]
	asked = ModelRequest(messages=shown, resolve_attachment=lambda _id: b"png")
	assert _openai_messages(asked, _model("", facts=blind))[1]["content"] == (
		"look\n[Attached image: shot.png]\n(image contents unavailable to the current model)"
	)


def test_replays_thinking_only_to_the_same_model():
	def wire(model="grove/acme/gpt", api="chat_completions"):
		content = [ThinkingContent(thinking="plan"), TextContent(text="answer")]
		turn = AssistantMessage(content=content, api=api, provider="grove", model=model)
		return _openai_messages(ModelRequest(messages=[turn]), _model(""))[1]

	assert wire() == {"role": "assistant", "content": "answer", "reasoning_content": "plan"}
	# a turn LiteLLM recorded for this model is still this model's
	assert wire(api="litellm") == wire()
	# another model gets the thinking as plain text
	assert wire(model="grove/acme/other") == {"role": "assistant", "content": "plananswer"}


def test_drops_failed_turns_and_the_results_answering_them():
	failed = AssistantMessage(content="partial", stop_reason="error")
	aborted = AssistantMessage(
		content=[ToolCall(id="c1", name="read", arguments={"path": "a.txt"})], stop_reason="aborted"
	)
	repair = ToolResult(tool_call_id="c1", name="read", content="interrupted", is_error=True)
	request = ModelRequest(messages=[failed, aborted, repair], system_prompt="s")

	# a call and its answer must both be dropped
	assert _openai_messages(request, _model("")) == [{"role": "system", "content": "s"}]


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

	wire = _openai_messages(ModelRequest(messages=messages), _model(""))

	assert [message["role"] for message in wire] == ["system", "user", "user", "assistant", "tool"]
	assert wire[-1]["content"] == "A"


# --- the answer ------------------------------------------------------------


async def test_streams_thinking_text_tools_and_usage():
	sse = _sse(
		_chunk({"reasoning_content": "pl"}),
		_chunk({"reasoning": "an"}),  # the field's name differs by provider
		_chunk({"content": "run"}),
		_chunk({"content": "ning"}),
		_call(0, "c1", name="bash", arguments='{"comm'),
		_call(0, arguments='and":"pwd"}'),
		_call(1, "c2", name="refresh"),
		_chunk({}, "tool_calls"),
		{
			"choices": [],
			"usage": {
				"prompt_tokens": 1_000_000,
				"completion_tokens": 100_000,
				"prompt_tokens_details": {"cached_tokens": 400_000},
			},
		},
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
		"tool_call_display_ready",  # a call without arguments is ready once the stream ends
		"assistant_message",
		"usage",
	]
	# each delta carries only what is new
	assert [event.thinking for event in events[:2]] == ["pl", "an"]
	assert [event.text for event in events[2:4]] == ["run", "ning"]
	# a call is ready to show once its arguments are whole
	assert (events[5].id, events[5].name, events[5].arguments) == ("c1", "bash", {"command": "pwd"})
	message, usage = events[-2:]
	assert message.content == [
		ThinkingContent(thinking="plan"),
		TextContent(text="running"),
		ToolCall(id="c1", name="bash", arguments={"command": "pwd"}),
		ToolCall(id="c2", name="refresh", arguments={}),
	]
	assert (message.api, message.provider, message.model) == ("chat_completions", "grove", "grove/acme/gpt")
	assert (message.stop_reason, message.response_id, message.response_model) == ("tool_use", "resp_1", None)
	assert (usage.input_tokens, usage.output_tokens, usage.cache_read_tokens) == (1_000_000, 100_000, 400_000)
	# 600k fresh input at $2, 400k cached at $0.20, 100k output at $10
	assert usage.cost == pytest.approx(1.2 + 0.08 + 1.0)


async def test_a_request_that_does_not_stream_gets_the_answer_alone():
	sse = _sse(_chunk({"content": "hello"}), _call(0, "c1", name="refresh"), _chunk({}, "tool_calls"), USAGE)
	events = await _collect(_model(sse), stream=False)

	assert [event.type for event in events] == ["assistant_message", "usage"]
	assert (events[0].text, events[0].tool_calls[0].name) == ("hello", "refresh")
	# a model the list does not have costs nothing
	assert (events[1].input_tokens, events[1].output_tokens, events[1].cost) == (12, 4, 0)


async def test_reads_the_data_lines_however_the_bytes_arrive():
	class Pieces(httpx.AsyncByteStream):
		async def __aiter__(self):
			# U+2028 is a line break to Python but plain text to JSON
			text = json.dumps(_chunk({"content": "two\u2028three é"}), ensure_ascii=False)
			end = json.dumps(_chunk({}, "stop"))
			# no space after `data:`, and no newline after the last line
			body = f": keep-alive\r\n\r\nevent: message\r\ndata: {text}\r\n\r\ndata: {{broken\n\ndata: 5\n\ndata:{end}"
			body = body.encode()
			for byte in body:  # every character and line ending arrives cut
				yield bytes([byte])

	events = await _collect(_model(lambda request: httpx.Response(200, stream=Pieces())))
	assert (events[-2].text, events[-2].stop_reason) == ("two\u2028three é", "stop")

	# nothing is read past [DONE]
	late = _answer() + _sse(_chunk({"content": " late"}), done=False)
	assert (await _collect(_model(late)))[-2].text == "ok"


async def test_usage_is_the_last_count_and_the_message_names_the_model_that_answered():
	running = {
		"choices": [],
		"usage": {"prompt_tokens": 1, "completion_tokens": 1, "prompt_tokens_details": None},
	}
	last = {
		"choices": [{"delta": {}, "finish_reason": None}],  # and a later chunk does not unfinish the answer
		"usage": {
			"prompt_tokens": 10,
			"completion_tokens": 4,
			"prompt_tokens_details": {"cached_tokens": 2, "cache_write_tokens": 3},
		},
	}
	answer = {**_chunk({"content": "ok"}, "stop"), "model": "acme/gpt-0613"}
	message, usage = (await _collect(_model(_sse(running, answer, last))))[-2:]

	assert (message.text, message.stop_reason, message.response_model) == ("ok", "stop", "acme/gpt-0613")
	counts = (usage.input_tokens, usage.output_tokens, usage.cache_read_tokens, usage.cache_write_tokens)
	assert counts == (10, 4, 2, 3)
	# a count without details is still a count
	usage = (await _collect(_model(_sse(answer, running))))[-1]
	assert (usage.input_tokens, usage.cache_read_tokens) == (1, 0)


async def test_reads_past_the_nulls_a_provider_puts_in_fields_it_does_not_use():
	sse = _sse(
		{
			**_chunk({"content": "o", "reasoning_content": None, "tool_calls": None}),
			"error": None,
			"usage": None,
		},
		{"choices": [{"delta": None, "finish_reason": None}]},
		_chunk({"tool_calls": [{"index": 0, "id": "c1", "function": None}]}),
		_chunk({"tool_calls": [{"index": 0, "function": {"name": "read", "arguments": None}}]}),
		_chunk({"content": "k"}, "tool_calls"),
		USAGE,
		{"choices": [], "usage": None},
	)
	message, usage = (await _collect(_model(sse)))[-2:]

	assert message.content == [
		TextContent(text="o"),
		ToolCall(id="c1", name="read", arguments={}),
		TextContent(text="k"),
	]
	assert (usage.input_tokens, usage.output_tokens) == (12, 4)


async def test_shows_a_tool_call_before_its_large_arguments_finish():
	sse = _sse(
		_call(0, "c1", name="edit", arguments='{"path":"a.py","edits":['),
		_call(0, arguments='{"old":"x","new":"y"}]}'),
		_chunk({}, "tool_calls"),
	)
	events = await _collect(_model(sse), tool_display_templates={"edit": "Editing file {{ path }}"})

	assert [event.type for event in events] == [
		"tool_call_started",
		"tool_call_display_ready",
		"assistant_message",
		"usage",
	]
	display = [DisplaySegment(text="Editing file "), DisplaySegment(text="a.py", arg="path")]
	assert (events[1].arguments, events[1].display) == ({"path": "a.py"}, display)
	call = events[2].tool_calls[0]
	assert (call.arguments, call.display) == ({"path": "a.py", "edits": [{"old": "x", "new": "y"}]}, display)


async def test_a_tool_call_keeps_its_place_and_starts_once_it_has_a_name_and_an_id():
	sse = _sse(
		_chunk({"reasoning": "a"}),
		_chunk({"content": "before"}),
		_chunk({"reasoning": "b"}),
		_call(0, "c1"),
		_call(0, name="bash", arguments="{}"),
		_call(1, name="read"),
		_call(1, "c2"),
		_call(2, arguments="{}"),  # never identified
		_chunk({"content": "after"}, "tool_calls"),
		USAGE,
	)
	events = await _collect(_model(sse))

	started = [(event.id, event.name) for event in events if event.type == "tool_call_started"]
	assert started == [("c1", "bash"), ("c2", "read")]
	assert events[-2].content == [
		ThinkingContent(thinking="a"),
		TextContent(text="before"),
		ThinkingContent(thinking="b"),
		ToolCall(id="c1", name="bash", arguments={}),
		ToolCall(id="c2", name="read", arguments={}),
		TextContent(text="after"),
	]


async def test_the_providers_finish_reason_decides_how_the_turn_stopped():
	text = _chunk({"content": "hi"})
	call = _call(0, "c1", name="bash", arguments='{"command":')
	cases = [
		(text, "stop", "stop"),
		(text, "content_filter", "error"),
		# a truncated call is still reported, but stays "length" so it never runs
		(call, "length", "length"),
		# some providers end a tool call with a plain stop
		(call, "stop", "tool_use"),
		# other spellings a gateway may pass on
		(text, "tool_use", "tool_use"),
		(call, "max_tokens", "length"),
		(call, "MAX_TOKENS", "length"),
		(call, "incomplete", "length"),
		(text, "error", "error"),
		(text, "network_error", "error"),
		(text, "insufficient_system_resource", "error"),
		(text, "abort", "aborted"),
		(text, "cancelled", "aborted"),
		(text, "canceled", "aborted"),
	]
	for chunk, finish_reason, stop_reason in cases:
		events = await _collect(_model(_sse(chunk, _chunk({}, finish_reason), USAGE)))
		assert events[-2].stop_reason == stop_reason, finish_reason
		# the user is told why an answer was stopped
		said = f"The provider stopped the answer: {finish_reason}" if stop_reason == "error" else None
		assert events[-2].error_message == said, finish_reason


async def test_arguments_that_are_not_a_json_object_go_back_to_the_model_as_an_error():
	cases = [
		('{"command":', "Invalid JSON in arguments for 'bash'; resend the call with valid JSON."),
		("[1]", "Arguments for 'bash' must be a JSON object."),
	]
	for arguments, error in cases:
		sse = _sse(_call(0, "c1", name="bash", arguments=arguments), _chunk({}, "tool_calls"), USAGE)
		call = (await _collect(_model(sse)))[-2].tool_calls[0]
		assert (call.arguments, call.error) == ({}, error)


async def test_keeps_an_answer_whose_stream_broke_after_it_finished():
	whole = _sse(_chunk({"content": "whole"}, "stop"), done=False)
	error = _sse({"error": {"message": "upstream broke off the stream", "type": "api_error"}}, done=False)
	cases = [
		httpx.Response(200, text=whole + error),
		httpx.Response(200, stream=_Body(whole, end=httpx.ReadError("connection lost"))),
		httpx.Response(200, stream=_Body(whole)),  # silence
	]
	for response in cases:
		model = _model(lambda request, response=response: response, params={"timeout": 0.05})
		events = await _collect(model)

		# only the usage that would have followed is lost
		assert [event.type for event in events] == ["text_delta", "assistant_message", "usage"]
		assert (events[1].text, events[1].stop_reason, events[2].input_tokens) == ("whole", "stop", 0)


# --- cancellation, retries, failures ---------------------------------------


async def test_cancellation_releases_the_request_wherever_it_waits():
	partial = _sse(_chunk({"content": "partial"}), done=False)
	cases = [
		# (status, body head, events, text); no status: the headers never arrive
		(None, "", ["assistant_message", "usage"], ""),
		(500, "", ["assistant_message", "usage"], ""),
		(200, partial, ["text_delta", "assistant_message", "usage"], "partial"),
	]
	for status, head, types, text in cases:
		body = _Body(head)

		async def handler(request):
			if status is None:
				body.started.set()
				try:
					await asyncio.Event().wait()
				finally:
					body.closed.set()
			return httpx.Response(status, stream=body)

		cancellation = asyncio.Event()
		task = asyncio.create_task(_collect(_model(handler), cancellation=cancellation))
		await asyncio.wait_for(body.started.wait(), timeout=1)
		cancellation.set()
		events = await task

		assert body.closed.is_set(), status
		assert [event.type for event in events] == types, status
		assert (events[-2].text, events[-2].stop_reason) == (text, "aborted"), status


async def test_cancellation_ends_the_wait_before_a_retry():
	def handler(request):
		return httpx.Response(429, headers={"retry-after": "30"}, json={"error": {"message": "slow down"}})

	cancellation = asyncio.Event()
	run = _model(handler).run(ModelRequest(messages=[UserMessage(content="hi")], cancellation=cancellation))
	events = []

	async def read():
		async for event in run:
			events.append(event)
			if event.type == "retry":
				cancellation.set()

	await asyncio.wait_for(read(), timeout=1)
	assert [event.type for event in events] == ["retry", "assistant_message", "usage"]
	assert events[1].stop_reason == "aborted"


async def test_transient_failures_retry_in_stream(monkeypatch):
	# no backoff wait, while a provider's own retry hint still applies
	monkeypatch.setattr("flow_harness.model.retry._RETRY_BASE_DELAY_SECONDS", 0)

	def status(code):
		return lambda request: httpx.Response(
			code, headers={"retry-after": "0.001"}, json={"error": {"message": "try again"}}
		)

	def stall(request):
		raise httpx.ReadTimeout("provider stalled", request=request)

	class Pings(httpx.AsyncByteStream):
		async def __aiter__(self):
			while True:
				yield b": keep-alive\n\n"
				await asyncio.sleep(0.005)

	partial = _sse(_chunk({"content": "par"}), done=False)
	silent = _sse({"error": {"message": "upstream went silent", "type": "api_error"}}, done=False)
	cases = [
		(status(429), "rate_limit", 0.001),
		(status(503), "overloaded", 0.001),
		(stall, "timeout", 0),
		# keep-alive lines alone do not count as an answer
		(lambda request: httpx.Response(200, stream=Pings()), "timeout", 0),
		(
			lambda request: httpx.Response(200, stream=_Body(partial, end=httpx.ReadError("lost"))),
			"transport",
			0,
		),
		# Grove reports a broken upstream inside the stream it already opened
		(lambda request: httpx.Response(200, text=partial + silent), "overloaded", 0),
		# a stream that ends without a finish reason was cut short
		(lambda request: httpx.Response(200, text=partial), "transport", 0),
	]
	for fail, kind, delay in cases:
		attempts = 0

		def handler(request):
			nonlocal attempts
			attempts += 1
			return fail(request) if attempts == 1 else httpx.Response(200, text=_answer())

		model = _model(handler, params={"timeout": 0.05})
		events = [event for event in await _collect(model) if event.type != "text_delta"]

		assert attempts == 2, kind
		assert [event.type for event in events] == ["retry", "retry", "assistant_message", "usage"], kind
		assert [(retry.status, retry.attempt, retry.kind) for retry in events[:2]] == [
			("scheduled", 2, kind),
			("started", 2, None),
		]
		assert events[0].delay_seconds == delay, kind
		assert events[2].text == "ok", kind


async def test_a_stream_that_fails_says_what_happened(monkeypatch):
	monkeypatch.setattr("flow_harness.model.retry._RETRY_BASE_DELAY_SECONDS", 0)

	def refuse(request):
		raise httpx.ConnectError("no route to the gateway")

	rejected = {"error": {"message": "bad tool schema", "type": "invalid_request_error"}}
	partial = _sse(_chunk({"content": "par"}), done=False)
	cases = [
		(_sse(rejected, done=False), "unknown", "invalid_request_error: bad tool schema"),
		(_sse({"error": True}, done=False), "unknown", "The provider ended the stream with an error"),
		# these two are tried again first
		(partial, "transport", "The stream ended before the answer was finished"),
		(refuse, "transport", "no route to the gateway"),
	]
	for provider, kind, detail in cases:
		with pytest.raises(ProviderError) as raised:
			await _collect(_model(provider))

		failure = raised.value
		assert (failure.provider, failure.kind, failure.status_code, failure.detail) == (
			"grove",
			kind,
			None,
			detail,
		)


async def test_permanent_failures_are_typed_and_not_retried():
	cases = [
		(400, {"message": "invalid tool schema", "type": "invalid_request_error"}, "invalid_request"),
		(401, {"message": "unknown api key", "type": "authentication_error"}, "auth"),
		(402, {"message": "key credits exhausted", "type": "billing_error"}, "unknown"),
		(400, "prompt is too long", "context_overflow"),  # some vendors send the message alone
		# only inside a stream does this type mean a fault worth another try
		(400, {"message": "no such model", "type": "one_api_error"}, "invalid_request"),
	]
	for status, error, kind in cases:
		attempts = 0

		def handler(request):
			nonlocal attempts
			attempts += 1
			return httpx.Response(status, json={"error": error})

		with pytest.raises(ProviderError) as raised:
			await _collect(_model(handler))

		message = error if isinstance(error, str) else f"{error['type']}: {error['message']}"
		failure = raised.value
		assert (attempts, failure.kind, failure.retryable, failure.status_code) == (1, kind, False, status)
		assert (failure.provider, failure.detail) == ("grove", message)
