"""Flow's own client for the chat completions API."""

import asyncio
import json
import re
import ssl
import subprocess
import sys
import traceback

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


def test_a_chat_with_an_api_key_provider_never_loads_litellm():
	script = """
import asyncio, json, sys, httpx
from flow_harness.events import UserMessage
from flow_harness.model import ModelRequest, get_model
from flow_harness.model.reasoning import reasoning_params

tools = [{"type": "function", "function": {"name": "bash", "parameters": {"type": "object"}}}]
sent = []

def handler(request):
	sent.append(json.loads(request.content))
	return httpx.Response(200, text=sys.argv[2 if request.url.path.endswith("/v1/messages") else 1])

async def run(model):
	return [event async for event in model.run(ModelRequest(messages=[UserMessage(content="hi")], tools=tools))]

names = ["deepseek/deepseek-v4-pro", "groq/openai/gpt-oss-120b", "cerebras/gpt-oss-120b", "xai/grok-4.5"]
names += ["openrouter/anthropic/claude-opus-5", "custom/openai/gpt-x", "my-server/unlisted"]
for name in names:
	for level in ("medium", "off"):
		params = reasoning_params(name, level)
		model = get_model(name, api_key="k", api_base="https://ai.example.com", params=params, api="chat_completions")
		model._client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
		assert asyncio.run(run(model))[-2].text == "ok", name
		assert (sent[-1]["model"], sent[-1]["tools"][0]["function"]["name"]) == (name.partition("/")[2], "bash")
assert len(sent) == 2 * len(names)
assert sent[0]["reasoning_effort"] == "high"  # the nearest level DeepSeek's model has
assert sent[1]["thinking"] == {"type": "disabled"}

model = get_model("anthropic/claude-opus-5", api_key="k", params=reasoning_params("anthropic/claude-opus-5", "high"))
model._client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
assert asyncio.run(run(model))[-2].text == "ok"
assert sent[-1]["output_config"] == {"effort": "high"}
assert "litellm" not in sys.modules
"""
	stop = {"type": "message_delta", "delta": {"stop_reason": "end_turn"}, "usage": {"output_tokens": 1}}
	claude = _sse(
		{"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}},
		{"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "ok"}},
		stop,
		done=False,
	)
	subprocess.run([sys.executable, "-c", script, _answer(), claude], check=True)


# --- the request -----------------------------------------------------------


async def test_sends_one_streamed_request_in_the_providers_words():
	sent = []

	def handler(request):
		sent.append(request)
		return httpx.Response(200, text=_answer())

	tools = [{"type": "function", "function": {"name": "bash", "parameters": {"type": "object"}}}]
	params = {"temperature": 0, "reasoning_effort": "high", "timeout": 300, "stream": False}
	thinks = ModelFacts(
		context_window=1, max_output_tokens=None, supports_images=False, prices={}, thinking=[]
	)
	model = _model(handler, headers={"X-Team": "a"}, params=params, facts=thinks)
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


async def test_a_models_headers_go_as_headers_and_its_other_params_as_body_fields():
	sent = []

	def handler(request):
		sent.append(request)
		return httpx.Response(200, text=_answer())

	params = {"temperature": 0, "headers": {"X-Team": "b", "X-Trace": "1"}, "timeout": 300, "seed": 1}
	await _collect(_model(handler, headers={"X-Team": "a"}, params=params))
	body = json.loads(sent[0].content)
	assert set(body) == {"model", "messages", "temperature", "seed", "stream", "stream_options"}
	assert (sent[0].headers["x-team"], sent[0].headers["x-trace"]) == ("b", "1")
	assert sent[0].extensions["timeout"]["read"] == 300
	assert "headers" in params  # the caller's dict is left as it was


def test_a_base_that_is_the_whole_address_is_not_given_the_path_twice():
	for base in ("https://gw.test/v1", "https://gw.test/v1/", "https://gw.test/v1/chat/completions"):
		model = ChatCompletionsModel("custom/gpt", provider="custom", model_id="gpt", api_base=base)
		assert model._url == "https://gw.test/v1/chat/completions", base


async def test_the_cap_on_the_answer_goes_out_under_the_name_the_provider_reads():
	sent = []

	def handler(request):
		sent.append(json.loads(request.content))
		return httpx.Response(200, text=_answer())

	def model(provider, base):
		built = _model(handler)
		built.provider, built._url = provider, f"{base}/chat/completions"
		return built

	# OpenAI's name on Grove and at OpenAI's own address; the common one elsewhere
	for provider, base in (
		("grove", "https://gw.test"),
		("acme", "https://api.openai.com/v1"),
		("deepseek", "https://api.deepseek.com"),
	):
		await _collect(model(provider, base), max_output_tokens=64)
	assert [(body.get("max_completion_tokens"), body.get("max_tokens")) for body in sent] == [
		(64, None),
		(64, None),
		(None, 64),
	]


async def test_openrouter_gets_cache_marks_for_the_models_that_read_them():
	sent = []

	def handler(request):
		sent.append(json.loads(request.content))
		return httpx.Response(200, text=_answer())

	def model(name):
		openrouter = _model(handler)
		openrouter.provider, openrouter._model_id = name.split("/", 1)
		return openrouter

	mark = {"type": "ephemeral"}
	tools = [
		{"type": "function", "function": {"name": "read", "parameters": {}}},
		{"type": "function", "function": {"name": "bash", "parameters": {}}},
	]
	call = AssistantMessage(content=[ToolCall(id="c1", name="bash", arguments={})], stop_reason="tool_use")
	result = ToolResult(tool_call_id="c1", name="bash", content="ok")
	picture = UserMessage(content=[TextContent(text="look"), IMAGE])
	request = {"system_prompt": "system", "tools": tools, "resolve_attachment": lambda _id: b"png"}

	for name in (
		"openrouter/anthropic/claude-x",
		"openrouter/google/gemini-x",
		"openrouter/minimax/minimax-x",
	):
		# the system prompt, the last thing the user side said and the last tool
		await _collect(model(name), [UserMessage(content="hi"), call, result], **request)
		body = sent.pop()
		assert [message["content"] for message in body["messages"]] == [
			[{"type": "text", "text": "system", "cache_control": mark}],
			"hi",
			None,
			[{"type": "text", "text": "ok", "cache_control": mark}],
		], name
		assert [tool.get("cache_control") for tool in body["tools"]] == [None, mark], name
	assert all("cache_control" not in tool for tool in tools)

	# a message of parts is marked on its last part; a turn with no words is not marked
	await _collect(model("openrouter/anthropic/claude-x"), [picture], **request)
	assert sent.pop()["messages"][1]["content"] == [
		{"type": "text", "text": "look"},
		{**PICTURE, "cache_control": mark},
	]
	await _collect(model("openrouter/anthropic/claude-x"), [UserMessage(content="")], system_prompt="")
	assert [message["content"] for message in sent.pop()["messages"]] == ["", ""]

	# no other model, and no other provider, is sent a mark
	for name in ("openrouter/openai/gpt-x", "grove/anthropic/claude-x", "custom/anthropic/claude-x"):
		await _collect(model(name), [UserMessage(content="hi"), call, result], **request)
		body = sent.pop()
		assert [message["content"] for message in body["messages"]] == ["system", "hi", None, "ok"], name
		assert body["tools"] == tools, name


async def test_a_thinking_level_goes_out_at_one_the_model_has():
	sent = []

	def handler(request):
		sent.append(json.loads(request.content))
		return httpx.Response(200, text=_answer())

	def facts(*options):
		thinking = None if options == (None,) else options
		return ModelFacts(
			context_window=1, max_output_tokens=None, supports_images=False, prices={}, thinking=thinking
		)

	async def thinking(effort, facts, model_id="acme/gpt", provider="grove", url=None, **kwargs):
		"""The thinking fields sent for a session at `effort`."""
		model = _model(handler, facts=facts, **kwargs)
		model._model_id, model.provider = model_id, provider
		model._url = url or model._url
		await _collect(model, params={"reasoning_effort": effort})
		return {
			key: sent[-1][key] for key in ("reasoning_effort", "thinking", "reasoning") if key in sent[-1]
		}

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
	# a model that does not think is sent none
	assert await thinking("high", facts(None)) == {}
	# one that thinks without listing its levels is sent a level every server knows
	for unknown in (facts(), facts({"type": "toggle"}), facts({"type": "budget_tokens", "min": 1024})):
		for effort, level in (("minimal", "low"), ("medium", "medium"), ("xhigh", "high"), ("max", "high")):
			assert await thinking(effort, unknown) == {"reasoning_effort": level}
	# one the list does not know thinks only as its own params say, as in pi
	assert await thinking("high", None) == {}
	assert await thinking("xhigh", None, params={"reasoning_effort": "max"}) == {"reasoning_effort": "high"}
	assert await thinking("off", None, params={"reasoning_effort": "high"}) == {}

	# "off" in the provider's own words, and only for a model the list says can stop thinking
	assert await thinking("off", model_facts("openai/gpt-6-luna")) == {"reasoning_effort": "none"}
	assert await thinking("off", deepseek, "deepseek/deepseek-v4-pro") == {"thinking": {"type": "disabled"}}
	# a level alone does not turn DeepSeek's thinking on, also at its address under another name
	for model_id, provider, url in (
		("deepseek/deepseek-v4-pro", "grove", None),
		("deepseek-v4-pro", "acme", "https://api.deepseek.com/chat/completions"),
	):
		assert await thinking("medium", deepseek, model_id, provider, url) == {
			"thinking": {"type": "enabled"},
			"reasoning_effort": "high",
		}
	# another host of its models has no switch: a level only (pi, opencode)
	go_deepseek = model_facts("opencode-go/deepseek-v4-pro")
	assert await thinking("off", go_deepseek, "deepseek-v4-pro", "opencode-go") == {
		"reasoning_effort": "high"
	}
	assert await thinking("medium", go_deepseek, "deepseek-v4-pro", "opencode-go") == {
		"reasoning_effort": "high"
	}
	assert await thinking("off", None, "deepseek-v4-flash", "ollama") == {"reasoning_effort": "none"}
	assert await thinking("off", None, "deepseek-v4-unlisted") == {}
	assert await thinking("low", None, "deepseek-v4-unlisted", params={"reasoning_effort": "low"}) == {
		"reasoning_effort": "low"
	}
	# behind Grove the vendor decides: DeepSeek's own models have the switch, Mistral's copy has not
	flash = model_facts("deepseek/deepseek-flash")
	assert await thinking("off", flash, "deepseek/deepseek-flash") == {"thinking": {"type": "disabled"}}
	assert await thinking("high", flash, "deepseek/deepseek-flash") == {
		"thinking": {"type": "enabled"},
		"reasoning_effort": "high",
	}
	assert await thinking("high", flash, "mistral/deepseek-v4-1-flash-1017") == {"reasoning_effort": "high"}
	# Mistral and OpenRouter take a level for it, and refuse or ignore the switch
	mistral_deepseek = model_facts("mistral/deepseek-v4-1-flash-1017")
	for provider in ("mistral", "openrouter"):
		assert await thinking("medium", deepseek, "deepseek/deepseek-v4-pro", provider) == {
			"reasoning_effort": "high"
		}
	assert await thinking("off", mistral_deepseek, "deepseek-v4-1-flash-1017", "mistral") == {
		"reasoning_effort": "none"
	}
	# OpenRouter has its own switch, for a DeepSeek model too
	toggle = facts({"type": "toggle"})
	for model_id in ("acme/gpt", "deepseek/deepseek-v4-pro"):
		assert await thinking("off", toggle, model_id, "openrouter") == {"reasoning": {"enabled": False}}
	# also under another name at its address
	openrouter_url = "https://openrouter.ai/api/v1/chat/completions"
	assert await thinking("off", toggle, "acme/gpt", "acme", openrouter_url) == {
		"reasoning": {"enabled": False}
	}
	# a model that cannot stop thinking gets its lowest level
	assert await thinking("off", low_only, provider="openrouter") == {"reasoning_effort": "low"}
	# Ollama lists no model: "none" stops any of them, and an older server knows three levels
	for provider in ("ollama", "ollama_chat"):
		assert await thinking("off", None, "qwen3", provider) == {"reasoning_effort": "none"}
		assert await thinking("high", None, "qwen3", provider) == {}
		for effort, level in (("minimal", "low"), ("medium", "medium"), ("xhigh", "high"), ("max", "high")):
			own = {"reasoning_effort": effort}
			assert await thinking(effort, None, "qwen3", provider, params=own) == {"reasoning_effort": level}
	assert await thinking("off", model_facts("openai/gpt-6.2-sol"), "openai/gpt-6.2-sol") == {
		"reasoning_effort": "low"
	}
	assert await thinking("off", facts({"type": "effort", "values": ["high", "max"]})) == {
		"reasoning_effort": "high"
	}
	for known, model_id in (
		(facts({"type": "toggle"}), "acme/gpt"),  # the switch is DeepSeek's: no other model is sent it
		(facts(None), "deepseek/plain"),  # a model that does not think gets no switch
	):
		assert await thinking("off", known, model_id) == {}, model_id
	# DeepSeek's own models have it whether listed or not
	for known in (facts(), None):
		assert await thinking("off", known, "deepseek/unlisted") == {"thinking": {"type": "disabled"}}

	# a value that is no level of Flow's goes as written
	assert await thinking("none", low_only) == {"reasoning_effort": "none"}
	# the session's level stands over the one in the model's params, the params' own fields over both
	assert await thinking("off", deepseek, "deepseek/deepseek-v4-x", params={"reasoning_effort": "max"}) == {
		"thinking": {"type": "disabled"}
	}
	own = {"thinking": {"type": "enabled"}}
	assert await thinking("off", deepseek, "deepseek/deepseek-v4-x", params=own) == own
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


def test_groq_and_mistral_are_not_sent_thinking_back_and_deepseek_always_gets_the_field():
	def wire(provider, content, model_id="acme/gpt", turn_model="acme/gpt"):
		turn = AssistantMessage(content=content, provider=provider, model=f"{provider}/{turn_model}")
		target = _model("")
		target.provider, target.model, target._model_id = provider, f"{provider}/acme/gpt", model_id
		return _openai_messages(ModelRequest(messages=[turn]), target)[1]

	thought = [ThinkingContent(thinking="plan"), TextContent(text="answer")]
	plain = {"role": "assistant", "content": "answer"}
	assert wire("groq", thought) == plain
	assert wire("mistral", thought) == plain
	assert wire("xai", thought) == {**plain, "reasoning_content": "plan"}
	# DeepSeek refuses a turn without the field while it thinks: a turn with no thinking of its own has it blank
	blank = {**plain, "reasoning_content": ""}
	for provider, model_id in (("deepseek", "deepseek-v4-pro"), ("openrouter", "DeepSeek/deepseek-v4-pro")):
		assert wire(provider, thought, model_id) == {**plain, "reasoning_content": "plan"}
		assert wire(provider, [TextContent(text="answer")], model_id) == blank
		assert wire(provider, thought, model_id, turn_model="other")["reasoning_content"] == ""
	assert "reasoning_content" not in wire("grove", [TextContent(text="answer")])
	# behind Grove the vendor decides
	assert wire("grove", [TextContent(text="answer")], "deepseek/deepseek-flash") == blank
	assert wire("grove", thought, "mistral/deepseek-v4-1-flash-1017") == plain
	# where the field is refused, a DeepSeek model gets none either
	assert wire("groq", [TextContent(text="answer")], "deepseek-r1-distill") == plain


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


async def test_usage_reads_deepseeks_cache_count_and_takes_a_stated_cost_over_the_lists():
	answer = _chunk({"content": "ok"}, "stop")

	async def usage(**counts):
		raw = {"prompt_tokens": 1_000_000, "completion_tokens": 0, **counts}
		return (await _collect(_model(_sse(answer, {"choices": [], "usage": raw}), facts=FACTS)))[-1]

	deepseek = await usage(prompt_cache_hit_tokens=400_000)
	assert (deepseek.input_tokens, deepseek.cache_read_tokens) == (1_000_000, 400_000)
	assert deepseek.cost == pytest.approx(0.6 * 2 + 0.4 * 0.2)  # the list's prices

	# xAI counts the thinking beside the answer; OpenAI counts it in
	details = {"completion_tokens_details": {"reasoning_tokens": 300}}
	beside = await usage(completion_tokens=14, total_tokens=1_000_314, **details)
	within = await usage(completion_tokens=314, total_tokens=1_000_314, **details)
	assert (beside.output_tokens, within.output_tokens) == (314, 314)
	assert (await usage(completion_tokens=14, **details)).output_tokens == 14  # no total to tell by

	assert (await usage(cost=0.25)).cost == 0.25  # OpenRouter's own figure
	assert (await usage(cost=0)).cost == 0  # a free model
	assert (await usage(cost=None)).cost == 2
	assert (await usage(cost=True)).cost == 2


async def test_usage_kimi_puts_inside_the_choice_is_read():
	choice = {
		"delta": {},
		"finish_reason": "stop",
		"usage": {"prompt_tokens": 9, "completion_tokens": 2, "cached_tokens": 4},
	}
	events = await _collect(_model(_sse(_chunk({"content": "hi"}), {"id": "r", "choices": [choice]})))

	usage = events[-1]
	assert (usage.input_tokens, usage.output_tokens, usage.cache_read_tokens) == (9, 2, 4)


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


async def test_tool_calls_a_server_does_not_number_are_told_apart_by_their_ids():
	def fragment(call_id=None, **function):
		call = {"function": function}
		if call_id:
			call["id"] = call_id
		return _chunk({"tool_calls": [call]})

	sse = _sse(
		fragment("c1", name="bash", arguments='{"command":'),
		fragment(arguments='"ls"}'),
		fragment("c1"),  # the same id again is the same call
		_chunk({"tool_calls": [{"id": "c2", "function": {"name": "read", "arguments": "{}"}}]}),
		_chunk({}, "tool_calls"),
		USAGE,
	)
	assert (await _collect(_model(sse)))[-2].content == [
		ToolCall(id="c1", name="bash", arguments={"command": "ls"}),
		ToolCall(id="c2", name="read", arguments={}),
	]


async def test_reads_mistrals_content_parts_and_arguments_sent_as_an_object():
	thought = {
		"type": "thinking",
		"thinking": [{"type": "text", "text": "pl"}, {"type": "text", "text": "an"}],
	}
	sse = _sse(
		_chunk({"content": [thought, {"type": "text", "text": "ans"}]}),
		_chunk(
			{
				"content": [
					{"type": "text", "text": "wer"},
					{"type": "image_url"},
					"stray",
					{"type": "thinking"},
				]
			}
		),
		_chunk(
			{"tool_calls": [{"index": 0, "id": "c1", "function": {"name": "bash", "arguments": {"a": 1}}}]}
		),
		_chunk({}, "tool_calls"),
		USAGE,
	)
	events = await _collect(_model(sse), stream=True)

	assert [event.thinking for event in events if event.type == "thinking_delta"] == ["plan"]
	assert [event.text for event in events if event.type == "text_delta"] == ["ans", "wer"]
	assert events[-2].content == [
		ThinkingContent(thinking="plan"),
		TextContent(text="answer"),
		ToolCall(id="c1", name="bash", arguments={"a": 1}),
	]


@pytest.mark.parametrize("numbered", [True, False])
async def test_a_tool_call_mistral_names_null_gets_an_id_of_its_own(numbered):
	def call(index, **function):
		fragment = {"id": "null", "function": function}
		if numbered:
			fragment["index"] = index
		return _chunk({"tool_calls": [fragment]})

	sse = _sse(
		call(0, name="bash", arguments="{"),
		call(0, arguments="}"),
		call(1, name="read", arguments="{}"),
		_chunk({}, "tool_calls"),
		USAGE,
	)
	events = await _collect(_model(sse), stream=True)

	first, second = events[-2].content
	assert (first.name, first.arguments, second.name, second.arguments) == ("bash", {}, "read", {})
	assert re.fullmatch("[a-f0-9]{9}", first.id) and re.fullmatch("[a-f0-9]{9}", second.id)
	assert first.id != second.id
	assert [event.id for event in events if event.type == "tool_call_started"] == [first.id, second.id]


async def test_mistral_gets_no_field_it_refuses_and_tool_call_ids_in_its_shape():
	sent = []

	def handler(request):
		sent.append(json.loads(request.content))
		return httpx.Response(200, text=_answer())

	messages = [
		UserMessage(content="hi"),
		AssistantMessage(
			content=[
				ToolCall(id="toolu_01AbCdEf", name="read", arguments={}),
				ToolCall(id="Ab3dE6gH9", name="read", arguments={}),
			],
			stop_reason="tool_use",
		),
		ToolResult(tool_call_id="toolu_01AbCdEf", name="read", content="a"),
		ToolResult(tool_call_id="Ab3dE6gH9", name="read", content="b"),
	]
	# Mistral, a provider of one's own at Mistral's address, and another
	for provider, url in (
		("mistral", None),
		("acme", "https://api.mistral.ai/v1/chat/completions"),
		("grove", None),
	):
		model = _model(handler)
		model.provider = provider
		model._url = url or model._url
		await _collect(model, messages)
	*mistrals, other = sent

	for mistral in mistrals:
		assert "stream_options" not in mistral and mistral["stream"] is True
		calls = [call["id"] for call in mistral["messages"][2]["tool_calls"]]
		# another model's id becomes nine letters and digits, the same for the call and its result
		assert re.fullmatch("[a-zA-Z0-9]{9}", calls[0]) and calls[0] != "toolu_01A"
		assert calls[1] == "Ab3dE6gH9"
		assert [message["tool_call_id"] for message in mistral["messages"][3:]] == calls
	assert other["stream_options"] == {"include_usage": True}
	assert [call["id"] for call in other["messages"][2]["tool_calls"]] == ["toolu_01AbCdEf", "Ab3dE6gH9"]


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
		(call, "model_length", "length"),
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

	def dropped(request):
		end = httpx.RemoteProtocolError("peer closed the connection")
		return httpx.Response(200, stream=_Body(end=end))

	rejected = {"error": {"message": "bad tool schema", "type": "invalid_request_error"}}
	partial = _sse(_chunk({"content": "par"}), done=False)
	cases = [
		(_sse(rejected, done=False), "unknown", "invalid_request_error: bad tool schema"),
		(_sse({"error": True}, done=False), "unknown", "The provider ended the stream with an error"),
		# a code in words is not an HTTP status
		(_sse({"error": {"code": "429", "message": "slow down"}}, done=False), "unknown", "429: slow down"),
		# these two are tried again first
		(partial, "transport", "The stream ended before the answer was finished"),
		(refuse, "transport", "no route to the gateway"),
		(dropped, "transport", "peer closed the connection"),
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

	# OpenRouter numbers an error in the stream with its HTTP status, and puts the provider's words apart
	sent = []
	numbered = {"code": 502, "message": "Provider returned error", "metadata": {"raw": "upstream is down"}}

	def handler(request):
		sent.append(request)
		return httpx.Response(200, text=_sse({"error": numbered}, done=False))

	with pytest.raises(ProviderError) as raised:
		await _collect(_model(handler))
	failure = raised.value
	assert (failure.kind, failure.status_code, len(sent)) == ("overloaded", 502, 3)  # tried again twice
	assert failure.detail == "Provider returned error: upstream is down"


async def test_a_key_is_sent_trimmed_and_an_error_never_shows_it():
	sent = []

	def handler(request):
		sent.append(request)
		if len(sent) == 1:
			return httpx.Response(200, text=_answer())
		raise httpx.LocalProtocolError("Illegal header value b'Bearer sk-secret'")

	model = ChatCompletionsModel(
		"deepseek/m",
		provider="deepseek",
		model_id="m",
		api_base="https://api.example.com",
		api_key=" sk-secret\n",
		client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
	)
	await _collect(model)
	assert sent[0].headers["authorization"] == "Bearer sk-secret"

	with pytest.raises(ProviderError) as raised:
		await _collect(model)
	failure = raised.value
	assert (failure.kind, failure.retryable, len(sent)) == ("invalid_request", False, 2)
	assert "sk-secret" not in "".join(traceback.format_exception(failure))

	# a key a header cannot carry at all fails the same way
	model._api_key = "sk-sécret"
	with pytest.raises(ProviderError) as raised:
		await _collect(model)
	assert (raised.value.kind, raised.value.retryable) == ("invalid_request", False)
	assert "sk-s" not in "".join(traceback.format_exception(raised.value))


async def test_half_an_emoji_is_sent_escaped():
	sent = []

	def handler(request):
		sent.append(request)
		return httpx.Response(200, text=_answer())

	await _collect(_model(handler), messages=[UserMessage(content="cut \ud83d off")])
	assert b"cut \\ud83d off" in sent[0].content
	assert sent[0].headers["content-type"] == "application/json"

	# a content type of the model's own is sent alone
	own = _model(handler, headers={"Content-Type": "application/json; charset=utf-8"})
	await _collect(own)
	assert sent[1].headers.get_list("content-type") == ["application/json; charset=utf-8"]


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
