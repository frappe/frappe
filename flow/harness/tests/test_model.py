import asyncio
import subprocess
import sys
from unittest.mock import patch

import httpx
import pytest

from flow_harness.events import (
	AssistantMessage,
	DisplaySegment,
	TextContent,
	ThinkingContent,
	ToolCall,
	ToolResult,
	UserMessage,
)
from flow_harness.model import (
	_NATIVE_PROVIDERS,
	LiteLLMModel,
	MockModel,
	ModelRequest,
	ProviderError,
	get_model,
	register_provider,
)
from flow_harness.model.catalog import model_facts
from flow_harness.model.discovery import context_window_for
from flow_harness.model.litellm import (
	_build_tool_call,
	_openai_messages,
	_stop_reason,
	_usage_event,
)
from flow_harness.model.provider_apis.anthropic_messages import AnthropicMessagesModel
from flow_harness.model.provider_apis.chat_completions import (
	ChatCompletionsCompatibility,
	ChatCompletionsModel,
)
from flow_harness.model.provider_apis.gemini import GeminiModel
from flow_harness.model.provider_apis.responses import ResponsesModel
from flow_harness.model.providers.codex import CodexModel
from flow_harness.model.tool_display import (
	extract_tool_call_display_metadata,
	tool_call_display_ready_event,
)

_CACHE = {"type": "ephemeral"}


def _chunk(delta: dict, finish_reason: str | None = None) -> dict:
	return {"choices": [{"delta": delta, "finish_reason": finish_reason}]}


def _stream(monkeypatch, chunks: list[dict]):
	async def completion(**kwargs):
		async def iterator():
			for chunk in chunks:
				yield chunk

		return iterator()

	monkeypatch.setattr("litellm.acompletion", completion)


async def _collect(gen):
	return [ev async for ev in gen]


def test_tool_call_display_is_early_bounded_and_complete():
	partial = '{"path":"ui/App.vue","edits":[{"old":"' + ("x" * 10_000)

	assert extract_tool_call_display_metadata(partial) == {"path": "ui/App.vue"}
	assert extract_tool_call_display_metadata({"command": "x" * 1_000}) == {"command": "x" * 512}

	template = "Searching {{ source }} for {{ query }}"

	def ready(template, arguments, **kwargs):
		event = tool_call_display_ready_event(
			"call-1", "web_search", arguments, display_template=template, **kwargs
		)
		if event is None or event.display is None:
			return None
		return "".join(segment.text for segment in event.display)

	assert ready(template, '{"source":"the web","query":"Flo') is None
	assert ready(template, '{"source":"the web","query":"Flow","options":[') == "Searching the web for Flow"
	assert ready("Opening page {{ page }}", '{"page":1') is None
	assert ready("Opening page {{ page }}", '{"page":10}', complete=True) == "Opening page 10"

	# a static label is ready before any argument arrives
	static = tool_call_display_ready_event("call-1", "bash", "", display_template="Running command")
	assert static is not None
	assert (static.arguments, static.display) == ({}, [DisplaySegment(text="Running command")])


async def test_mock_echoes_with_deltas_only_when_streaming():
	events = await _collect(MockModel().run(ModelRequest(messages=[UserMessage(content="hi there")])))
	types = [e.type for e in events]
	assert types[-2:] == ["assistant_message", "usage"]
	assert all(t == "text_delta" for t in types[:-2])
	assert len(types) > 2  # streamed as several deltas

	assistant = events[-2]
	assert assistant.text == "Mock reply to: hi there"
	assert "".join(e.text for e in events[:-2]) == assistant.text

	quiet = await _collect(MockModel().run(ModelRequest(messages=[UserMessage(content="hi")], stream=False)))
	assert [e.type for e in quiet] == ["assistant_message", "usage"]


async def test_mock_scripted_replies_multi_turn():
	call = ToolCall(id="c1", name="web_search", arguments={"query": "Flow"})
	model = MockModel(replies=[AssistantMessage(content=[call]), AssistantMessage(content="done")])
	request = ModelRequest(
		messages=[UserMessage(content="go")],
		tool_display_templates={"web_search": "Searching the web for {{ query }}"},
	)

	first = await _collect(model.run(request))
	assert [e.type for e in first] == [
		"tool_call_started",
		"tool_call_display_ready",
		"assistant_message",
		"usage",
	]
	assert first[0].id == "c1" and first[0].name == "web_search"
	assert first[1].arguments == {"query": "Flow"}
	assert first[2].tool_calls[0].args == {"query": "Flow"}
	# the display renders on the live event and the durable call alike
	display = [
		DisplaySegment(text="Searching the web for "),
		DisplaySegment(text="Flow", arg="query"),
	]
	assert first[1].display == display
	assert first[2].tool_calls[0].display == display

	second = await _collect(model.run(request))
	assert second[-2].text == "done"


async def test_litellm_cancellation_closes_active_stream(monkeypatch):
	class BlockingStream:
		def __init__(self):
			self.started = asyncio.Event()
			self.closed = asyncio.Event()

		def __aiter__(self):
			return self

		async def __anext__(self):
			self.started.set()
			await asyncio.Event().wait()

		async def aclose(self):
			self.closed.set()

	stream = BlockingStream()

	async def completion(**kwargs):
		return stream

	monkeypatch.setattr("litellm.acompletion", completion)
	cancellation = asyncio.Event()
	model = LiteLLMModel("openai/test")
	task = asyncio.create_task(
		_collect(
			model.run(
				ModelRequest(
					messages=[UserMessage(content="hi")],
					cancellation=cancellation,
				)
			)
		)
	)
	await stream.started.wait()
	cancellation.set()
	events = await asyncio.wait_for(task, timeout=1)

	assert stream.closed.is_set()
	assert [event.type for event in events] == ["assistant_message", "usage"]
	assert events[0].stop_reason == "aborted"


async def test_litellm_retries_a_stream_that_goes_silent(monkeypatch):
	monkeypatch.setattr("flow_harness.model.litellm.STREAM_IDLE_TIMEOUT_SECONDS", 0.05)
	monkeypatch.setattr("flow_harness.model.retry._retry_delay_seconds", lambda error, retry_index: 0)
	attempts = 0
	closed = []

	class SilentStream:
		def __aiter__(self):
			return self

		async def __anext__(self):
			await asyncio.Event().wait()

		async def aclose(self):
			closed.append(self)

	async def completion(**kwargs):
		nonlocal attempts
		attempts += 1
		if attempts == 1:
			await asyncio.Event().wait()
		if attempts == 2:
			return SilentStream()

		async def iterator():
			yield _chunk({"content": "back"}, finish_reason="stop")

		return iterator()

	monkeypatch.setattr("litellm.acompletion", completion)
	model = LiteLLMModel("openai/test")
	events = await asyncio.wait_for(
		_collect(model.run(ModelRequest(messages=[UserMessage(content="hi")]))), timeout=2
	)

	assert attempts == 3
	assert len(closed) == 1
	assert [e.kind for e in events if e.type == "retry" and e.status == "scheduled"] == ["timeout"] * 2
	message = next(e for e in events if e.type == "assistant_message")
	assert message.text == "back"


async def test_litellm_nonstream_timeout_exhausts_retries(monkeypatch):
	monkeypatch.setattr("flow_harness.model.litellm.STREAM_IDLE_TIMEOUT_SECONDS", 0.02)
	monkeypatch.setattr("flow_harness.model.retry._retry_delay_seconds", lambda error, retry_index: 0)
	attempts = 0

	async def completion(**kwargs):
		nonlocal attempts
		attempts += 1
		await asyncio.Event().wait()

	monkeypatch.setattr("litellm.acompletion", completion)
	request = ModelRequest(messages=[UserMessage(content="hi")], stream=False)
	model = LiteLLMModel("openai/test")
	with pytest.raises(ProviderError) as raised:
		await asyncio.wait_for(_collect(model.run(request)), timeout=1)
	assert (raised.value.kind, raised.value.retryable, attempts) == ("timeout", True, 3)


@pytest.mark.parametrize("stream", [True, False])
@pytest.mark.parametrize("source", ["params", "sdk"])
async def test_litellm_honors_longer_timeouts(monkeypatch, stream, source):
	monkeypatch.setattr("flow_harness.model.litellm.STREAM_IDLE_TIMEOUT_SECONDS", 0.01)
	monkeypatch.setattr("flow_harness.model.retry._retry_delay_seconds", lambda error, retry_index: 0)
	attempts = 0

	async def completion(**kwargs):
		nonlocal attempts
		attempts += 1
		await asyncio.sleep(0.03)
		if not stream:
			return {"choices": [{"message": {"content": "done"}, "finish_reason": "stop"}]}

		async def iterator():
			await asyncio.sleep(0.03)
			yield _chunk({"content": "done"}, finish_reason="stop")

		return iterator()

	monkeypatch.setattr("litellm.acompletion", completion)
	params = {"timeout": 1.0} if source == "params" else None
	if source == "sdk":
		monkeypatch.setattr("litellm.request_timeout", 1.0)
	model = LiteLLMModel("openai/test")
	request = ModelRequest(messages=[UserMessage(content="hi")], stream=stream, params=params)
	events = await asyncio.wait_for(_collect(model.run(request)), timeout=1)
	assert attempts == 1
	assert next(e for e in events if e.type == "assistant_message").text == "done"
	assert not any(e.type == "retry" for e in events)


async def test_litellm_disables_sdk_retries_and_owns_the_attempts(monkeypatch):
	"""One acompletion call is one provider attempt; the retry budget lives in Flow."""
	monkeypatch.setattr("flow_harness.model.retry._retry_delay_seconds", lambda error, retry_index: 0)
	seen_kwargs = {}
	attempts = 0

	async def completion(**kwargs):
		import litellm

		nonlocal attempts
		attempts += 1
		seen_kwargs.update(kwargs)
		request = httpx.Request("POST", "https://provider.test")
		response = httpx.Response(429, headers={"retry-after": "3"}, request=request)
		raise litellm.RateLimitError(
			message="rate limited",
			llm_provider="openai",
			model="test",
			response=response,
		)

	monkeypatch.setattr("litellm.acompletion", completion)
	model = LiteLLMModel("openai/test")

	with pytest.raises(ProviderError) as raised:
		await _collect(model.run(ModelRequest(messages=[UserMessage(content="hi")], stream=False)))

	assert seen_kwargs["num_retries"] == 0
	assert attempts == 3  # the shared envelope exhausted its transient budget
	assert raised.value.kind == "rate_limit"
	assert raised.value.retryable is True
	assert raised.value.status_code == 429
	assert raised.value.retry_after_seconds == 3


def test_get_model_dispatches_on_the_name_prefix():
	assert isinstance(get_model("mock"), MockModel)

	async def refresh_auth(rejected_token):
		raise AssertionError("never called here")

	codex = get_model("codex/gpt-test", api_key="token", refresh_auth=refresh_auth)
	assert isinstance(codex, CodexModel)
	assert codex._refresh_auth is refresh_auth

	sentinel = MockModel()
	register_provider("dummy", lambda name, **kwargs: sentinel)
	try:
		assert get_model("dummy/whatever") is sentinel
	finally:
		_NATIVE_PROVIDERS.pop("dummy", None)

	# any other prefix falls through to litellm
	model = get_model("azure/gpt-test", api_key="sk-test", api_base="https://x")
	assert isinstance(model, LiteLLMModel)
	assert (model.name, model._api_key, model._api_base) == (
		"azure/gpt-test",
		"sk-test",
		"https://x",
	)


def test_gateway_model_takes_limits_from_the_id_behind_its_prefix(monkeypatch):
	bundled = {"openai": {"gpt-x": {"context": 400_000, "output": 64_000, "images": True, "tools": True}}}
	monkeypatch.setattr("flow_harness.model.catalog._bundled_models", lambda: bundled)

	gateway = LiteLLMModel("custom/openai/gpt-x")
	assert (gateway.context_window, gateway.max_output_tokens) == (400_000, 64_000)
	assert context_window_for("custom/openai/gpt-x") == 400_000
	assert LiteLLMModel("custom/vendor/unmapped").context_window is None


def test_opencode_go_asks_each_model_on_the_api_the_list_names_for_it():
	go = "https://opencode.ai/inference/go"
	messages, chat, responses = AnthropicMessagesModel, ChatCompletionsModel, ResponsesModel
	cases = [
		# (name, the gateway's address given, class, url)
		("opencode-go/kimi-k3", None, chat, f"{go}/openai/v1/chat/completions"),
		("opencode-go/minimax-m3.1-flash", None, chat, f"{go}/openai/v1/chat/completions"),
		("opencode-go/gpt-6-luna", None, responses, f"{go}/openai/v1/responses"),
		("opencode-go/grok-4.7", None, responses, f"{go}/openai/v1/responses"),
		("opencode-go/crouton-alpha-free", None, responses, f"{go}/openai/v1/responses"),
		("opencode-go/minimax-m3", None, messages, f"{go}/anthropic/v1/messages"),
		("opencode-go/qwen4-max", None, messages, f"{go}/anthropic/v1/messages"),
		("opencode-go/claude-haiku-5-5", None, messages, f"{go}/anthropic/v1/messages"),
		(
			"opencode-go/gemini-4-argon",
			None,
			GeminiModel,
			f"{go}/google/v1beta/models/gemini-4-argon:streamGenerateContent?alt=sse",
		),
		# a model the list does not know is asked like most of them
		("opencode-go/gpt-unlisted", None, chat, f"{go}/openai/v1/chat/completions"),
		# a base given is the gateway's versioned root, as LiteLLM took it
		("opencode-go/kimi-k3", "https://proxy.test/v1/", chat, "https://proxy.test/v1/chat/completions"),
		("opencode-go/minimax-m3", "https://proxy.test/v1", messages, "https://proxy.test/v1/messages"),
	]
	with patch.dict(sys.modules, {"litellm": None}):
		for name, api_base, build, url in cases:
			model = get_model(name, api_key="sk-go", api_base=api_base)
			assert type(model) is build and model._url == url, (name, api_base)
			assert (model.provider, model.model, model._model_id) == (
				"opencode-go",
				name,
				name.partition("/")[2],
			)
			assert model._facts == model_facts(name)
			assert (
				getattr(model, "_compatibility", ChatCompletionsCompatibility()).max_tokens_field
				== "max_tokens"
			), name

	listed = get_model("opencode-go/kimi-k3", api_key="sk-go")
	assert (listed.context_window, listed.supports_images) == (1_048_576, True)
	assert listed._facts.efforts == ["max"] and listed._facts.prices == {}  # a subscription has no prices
	assert get_model("opencode-go/gpt-unlisted", api_key="sk-go").supports_images is None

	# the gateway refuses a request without a session id: the chat's, else one of the call's own
	chat = [
		get_model(name, session_id="chat-1")._headers
		for name in ("opencode-go/kimi-k3", "opencode-go/minimax-m3")
	]
	assert chat == [{"x-opencode-session": "chat-1"}] * 2
	first, second = (get_model("opencode-go/kimi-k3")._headers["x-opencode-session"] for _ in range(2))
	assert len(first) == 32 and first != second
	# one given stands, in any case and from the params too
	given = get_model("opencode-go/kimi-k3", headers={"X-OpenCode-Session": "s1"}, session_id="chat-1")
	assert given._headers == {"X-OpenCode-Session": "s1"}
	params = {"headers": {"X-OpenCode-Session": "s2"}}
	assert get_model("opencode-go/kimi-k3", params=params, session_id="chat-1")._headers == {
		"X-OpenCode-Session": "s2"
	}

	with pytest.raises(ValueError, match="opencode-go/<model-id>"):
		get_model("opencode-go")


def test_grove_sends_claude_to_its_anthropic_api_and_the_rest_to_its_openai_api(monkeypatch):
	bundled = {
		"anthropic": {"claude-x": {"context": 200_000, "output": 64_000, "images": True, "tools": True}},
		"openai": {"gpt-x": {"context": 272_000, "output": 128_000, "images": False, "tools": True}},
	}
	monkeypatch.setattr("flow_harness.model.catalog._bundled_models", lambda: bundled)
	gateway = "https://ai.example.com/"
	access = {"api_key": "grove-key", "api_base": gateway, "headers": {"X-Team": "a"}, "params": {"seed": 1}}

	# each model by the id Grove lists it under, with its vendor's facts
	messages = (
		AnthropicMessagesModel,
		"https://ai.example.com/anthropic/v1/messages",
		{"anthropic-version": "2023-06-01", "X-Team": "a", "x-api-key": "grove-key"},
	)
	chat = (
		ChatCompletionsModel,
		"https://ai.example.com/openai/v1/chat/completions",
		{"X-Team": "a", "Authorization": "Bearer grove-key"},
	)
	for name, (kind, url, headers), facts in (
		("grove/anthropic/claude-x", messages, (200_000, 64_000, True)),
		("grove/openai/gpt-x", chat, (272_000, 128_000, False)),
		("grove/baseten/unlisted", chat, (None, None, None)),
	):
		model = get_model(name, **access)
		assert type(model) is kind, name
		assert model._request_headers() == headers
		assert model._params == {"seed": 1}
		assert (model._url, model._model_id) == (url, name.removeprefix("grove/"))
		assert (model.provider, model.model, model.name) == ("grove", name, name)
		assert (model.context_window, model.max_output_tokens, model.supports_images) == facts, name

	for name, api_base in (("grove", gateway), ("grove/openai/gpt-6-luna", None)):
		with pytest.raises(ValueError, match="grove/<model-id>"):
			get_model(name, api_base=api_base)


def test_a_provider_runs_on_the_client_of_its_api_at_its_address(monkeypatch):
	bundled = {
		"anthropic": {"claude-x": {"context": 200_000, "output": 64_000, "images": True, "tools": True}},
		"openai": {
			"gpt-x": {"context": 272_000, "output": 128_000, "images": False, "tools": True},
		},
		"openrouter": {"openai/gpt-x": {"context": 100_000, "output": 8_000, "images": True, "tools": True}},
	}
	monkeypatch.setattr("flow_harness.model.catalog._bundled_models", lambda: bundled)
	messages, chat, responses, gemini = (
		AnthropicMessagesModel,
		ChatCompletionsModel,
		ResponsesModel,
		GeminiModel,
	)
	google = "https://generativelanguage.googleapis.com/v1beta/models"
	cases = [
		# (name, the base given, class, url, the model's context window)
		("anthropic/claude-x", None, messages, "https://api.anthropic.com/v1/messages", 200_000),
		("anthropic/claude-x", "https://proxy.test/", messages, "https://proxy.test/v1/messages", 200_000),
		("openai/gpt-x", None, responses, "https://api.openai.com/v1/responses", 272_000),
		(
			"openai/gpt-x",
			"https://api.openai.com/v1/",
			responses,
			"https://api.openai.com/v1/responses",
			272_000,
		),
		# at another address it is still the Responses API, as in pi
		("openai/gpt-x", "http://gw.test/v1", responses, "http://gw.test/v1/responses", 272_000),
		("gemini/gemini-x", None, gemini, f"{google}/gemini-x:streamGenerateContent?alt=sse", None),
		("deepseek/deepseek-x", None, chat, "https://api.deepseek.com/chat/completions", None),
		(
			"deepseek/deepseek-x",
			"https://proxy.test/v1",
			chat,
			"https://proxy.test/v1/chat/completions",
			None,
		),
		("groq/openai/gpt-x", None, chat, "https://api.groq.com/openai/v1/chat/completions", 272_000),
		("cerebras/gpt-x", None, chat, "https://api.cerebras.ai/v1/chat/completions", None),
		("xai/grok-x", None, chat, "https://api.x.ai/v1/chat/completions", None),
		("mistral/mistral-x", None, chat, "https://api.mistral.ai/v1/chat/completions", None),
		# its own row first, then the one of the id behind its prefix
		("openrouter/openai/gpt-x", None, chat, "https://openrouter.ai/api/v1/chat/completions", 100_000),
		# Ollama serves OpenAI's API under /v1, whatever address is given
		("ollama/qwen3", None, chat, "http://localhost:11434/v1/chat/completions", None),
		(
			"ollama_chat/qwen3",
			"http://box.test:11434/",
			chat,
			"http://box.test:11434/v1/chat/completions",
			None,
		),
		("ollama/qwen3", "http://box.test:11434/v1", chat, "http://box.test:11434/v1/chat/completions", None),
		(
			"ollama/qwen3",
			"http://box.test:11434/api/",
			chat,
			"http://box.test:11434/v1/chat/completions",
			None,
		),
		(
			"ollama/qwen3",
			"http://box.test:11434/v1/chat/completions",
			chat,
			"http://box.test:11434/v1/chat/completions",
			None,
		),
		(
			"custom/openai/gpt-x",
			"http://gw.test/v1",
			chat,
			"http://gw.test/v1/chat/completions",
			272_000,
		),
		("my-server/unlisted", "http://gw.test", chat, "http://gw.test/chat/completions", None),
		# the whole address given as the base is not doubled
		(
			"custom/unlisted",
			"http://gw.test/v1/chat/completions",
			chat,
			"http://gw.test/v1/chat/completions",
			None,
		),
	]
	with patch.dict(sys.modules, {"litellm": None}):  # none of them loads LiteLLM
		for name, api_base, build, url, context_window in cases:
			# a provider of one's own names its API; a listed one's API is its own
			model = get_model(
				name,
				api_key="key",
				api_base=api_base,
				headers={"X-Team": "a"},
				params={"seed": 1},
				api="chat_completions",
			)
			assert type(model) is build, name
			assert (model._url, model._model_id) == (url, name.partition("/")[2]), name
			assert (model.provider, model.model, model.name) == (name.partition("/")[0], name, name)
			assert (model._api_key, model._headers, model._params) == ("key", {"X-Team": "a"}, {"seed": 1})
			assert model.context_window == context_window, name
			assert (
				getattr(model, "_compatibility", ChatCompletionsCompatibility()).max_tokens_field
				== "max_tokens"
			), name

	# a server of one's own has no address but the one given
	for name in ("custom/gpt-x", "deepseek"):
		with pytest.raises(ValueError, match="<model-id>"):
			get_model(name, api_key="key", api="chat_completions")


def test_no_registered_provider_loads_litellm():
	script = """
import sys
from flow_harness.model import _NATIVE_PROVIDERS, get_model
from flow_harness.model.reasoning import reasoning_params

assert len(_NATIVE_PROVIDERS) == 15, sorted(_NATIVE_PROVIDERS)
for prefix in _NATIVE_PROVIDERS:
	name = f"{prefix}/model-x"
	for level in ("high", "off"):
		model = get_model(name, api_key="k", api_base="https://ai.example.com", params=reasoning_params(name, level))
		model.context_window, model.max_output_tokens, model.supports_images
own = get_model("acme/model-x", api="responses", api_base="https://ai.example.com")
own.context_window, reasoning_params("acme/model-x", "high")
assert "litellm" not in sys.modules
"""
	subprocess.run([sys.executable, "-c", script], check=True)


def test_a_provider_of_ones_own_runs_on_the_client_of_the_api_named_with_it(monkeypatch):
	bundled = {"openai": {"gpt-x": {"context": 272_000, "output": 128_000, "images": False, "tools": True}}}
	monkeypatch.setattr("flow_harness.model.catalog._bundled_models", lambda: bundled)
	cases = [
		("chat_completions", ChatCompletionsModel, "http://gw.test/v1/chat/completions"),
		# the API's own version in the base is not doubled
		("anthropic_messages", AnthropicMessagesModel, "http://gw.test/v1/messages"),
		("responses", ResponsesModel, "http://gw.test/v1/responses"),
		("gemini", GeminiModel, "http://gw.test/v1/models/openai/gpt-x:streamGenerateContent?alt=sse"),
	]
	with patch.dict(sys.modules, {"litellm": None}):
		for api, build, url in cases:
			model = get_model("acme/openai/gpt-x", api=api, api_key="key", api_base="http://gw.test/v1")
			assert type(model) is build and model._url == url, api
			assert (model.provider, model.model, model._model_id) == (
				"acme",
				"acme/openai/gpt-x",
				"openai/gpt-x",
			)
			# the facts of the id behind the name
			assert model.context_window == 272_000
		assert (
			get_model(
				"acme/m", api="chat_completions", api_base="http://gw.test"
			)._compatibility.max_tokens_field
			== "max_tokens"
		)

		with pytest.raises(ValueError, match="base URL"):
			get_model("acme/gpt-x", api="chat_completions", api_key="key")
		with pytest.raises(ValueError, match="Unknown API 'soap'"):
			get_model("acme/gpt-x", api="soap", api_base="http://gw.test")

	# a registered provider keeps its own API, and a name with no API goes the old way
	assert type(get_model("anthropic/claude-x", api="chat_completions")) is AnthropicMessagesModel
	assert isinstance(get_model("acme/gpt-x", api_base="http://gw.test"), LiteLLMModel)


def test_stop_reason_prefers_the_provider_signal_over_tool_presence():
	assert _stop_reason("length", has_tools=True) == "length"
	assert _stop_reason("content_filter", has_tools=True) == "error"
	# a plain stop is still upgraded, which is why has_tools exists
	assert _stop_reason("stop", has_tools=True) == "tool_use"
	assert _stop_reason(None, has_tools=True) == "tool_use"
	assert _stop_reason("tool_calls", has_tools=False) == "tool_use"


async def test_litellm_emits_metadata_before_large_arguments_finish(monkeypatch):
	_stream(
		monkeypatch,
		[
			_chunk(
				{
					"tool_calls": [
						{
							"index": 0,
							"id": "c1",
							"function": {
								"name": "edit",
								"arguments": '{"path":"a.py","edits":[',
							},
						}
					]
				}
			),
			_chunk(
				{
					"tool_calls": [
						{
							"index": 0,
							"function": {"arguments": '{"old":"x","new":"y"}]}'},
						}
					]
				}
			),
			_chunk({}, "tool_calls"),
		],
	)

	events = await _collect(
		LiteLLMModel("gpt-4").run(
			ModelRequest(
				messages=[UserMessage(content="hi")],
				tool_display_templates={"edit": "Editing file {{ path }}"},
			)
		)
	)

	assert [event.type for event in events] == [
		"tool_call_started",
		"tool_call_display_ready",
		"assistant_message",
		"usage",
	]
	display = [DisplaySegment(text="Editing file "), DisplaySegment(text="a.py", arg="path")]
	assert events[1].arguments == {"path": "a.py"}
	assert events[1].display == display
	assert events[2].tool_calls[0].arguments == {
		"path": "a.py",
		"edits": [{"old": "x", "new": "y"}],
	}
	assert events[2].tool_calls[0].display == display


async def test_litellm_settles_tool_calls_when_the_stream_ends(monkeypatch):
	cases = [
		# a no-argument tool is ready only once the stream ends
		({"name": "refresh"}, "tool_calls", {}, "tool_use"),
		# a truncated call is still reported, but stays "length" so it never runs
		({"name": "bash", "arguments": '{"command":"ls"}'}, "length", {"command": "ls"}, "length"),
	]
	for function, finish_reason, arguments, stop_reason in cases:
		_stream(
			monkeypatch,
			[
				_chunk({"tool_calls": [{"index": 0, "id": "c1", "function": function}]}),
				_chunk({}, finish_reason),
			],
		)

		events = await _collect(LiteLLMModel("gpt-4").run(ModelRequest(messages=[UserMessage(content="hi")])))

		assert [event.type for event in events] == [
			"tool_call_started",
			"tool_call_display_ready",
			"assistant_message",
			"usage",
		], finish_reason
		assert events[1].arguments == arguments, finish_reason
		assert (events[2].tool_calls[0].id, events[2].stop_reason) == ("c1", stop_reason), finish_reason


def test_build_tool_call_reports_bad_arguments_instead_of_raising():
	cases = [
		('{"command": "ls"}', {"command": "ls"}, False),
		("", {}, False),
		('{"command": ', {}, True),  # malformed JSON
		("[1, 2, 3]", {}, True),  # not an object
	]
	for raw, args, failed in cases:
		tc = _build_tool_call("c1", "bash", raw)
		assert tc.args == args, raw
		assert (tc.error is not None) is failed, raw


def test_litellm_replays_reasoning_only_to_the_same_model():
	def wire(content, model="anthropic/claude", target="anthropic/claude"):
		source = AssistantMessage(
			content=content, api="litellm", provider=model.split("/", 1)[0], model=model
		)
		return _openai_messages([source], LiteLLMModel(target), "system")[1]

	signed = [ThinkingContent(thinking="plan", thinking_signature="opaque"), TextContent(text="answer")]
	same = wire(signed)
	assert same["reasoning_content"] == "plan"
	assert same["thinking_blocks"] == [{"type": "thinking", "thinking": "plan", "signature": "opaque"}]
	assert same["content"] == "answer"

	# another model gets the thinking as plain text
	different = wire(signed, target="anthropic/claude-new")
	assert "reasoning_content" not in different
	assert "thinking_blocks" not in different
	assert different["content"] == "plananswer"

	# redacted thinking replays as its opaque payload only
	redacted = wire([ThinkingContent(thinking="", thinking_signature="enc", redacted=True)])
	assert redacted["thinking_blocks"] == [{"type": "redacted_thinking", "data": "enc"}]
	assert "reasoning_content" not in redacted

	# unsigned thinking cannot be verified upstream, so it never goes out as a block
	unsigned = wire([ThinkingContent(thinking="plan")])
	assert "thinking_blocks" not in unsigned
	assert unsigned["reasoning_content"] == "plan"

	# Groq rejects reasoning_content on its own turns
	groq = "groq/openai/gpt-oss-120b"
	groq_wire = wire([ThinkingContent(thinking="plan"), TextContent(text="answer")], groq, groq)
	assert "reasoning_content" not in groq_wire
	assert groq_wire["content"] == "answer"


async def test_litellm_streams_thinking_and_seals_each_signature(monkeypatch):
	cases = [
		(
			# litellm repeats the accumulated thinking on the signature chunk and blanks
			# reasoning_content there (llms/anthropic/chat/handler.py)
			"anthropic/claude",
			[
				{
					"reasoning_content": "plan ",
					"thinking_blocks": [{"type": "thinking", "thinking": "plan "}],
				},
				{"reasoning_content": "more", "thinking_blocks": [{"type": "thinking", "thinking": "more"}]},
				{
					"reasoning_content": "",
					"thinking_blocks": [{"type": "thinking", "thinking": "plan more", "signature": "sig-1"}],
				},
			],
			["plan ", "more"],
			[("plan more", "sig-1", False)],
		),
		(
			# a signature seals its block; litellm resets its per-block accumulator on
			# content_block_start, so the second signature restates only the second block
			"anthropic/claude",
			[
				{"thinking_blocks": [{"type": "thinking", "thinking": "first"}]},
				{"thinking_blocks": [{"type": "thinking", "thinking": "first", "signature": "sig-a"}]},
				{"thinking_blocks": [{"type": "thinking", "thinking": "second"}]},
				{"thinking_blocks": [{"type": "thinking", "thinking": "second", "signature": "sig-b"}]},
			],
			["first", "second"],
			[("first", "sig-a", False), ("second", "sig-b", False)],
		),
		(
			# Gemini signs the thought part it streams, so the text is new, not a replay
			"gemini/gemini-3-pro",
			[
				{"thinking_blocks": [{"type": "thinking", "thinking": "weigh "}]},
				{"thinking_blocks": [{"type": "thinking", "thinking": "options", "signature": "sig-g"}]},
			],
			["weigh ", "options"],
			[("weigh options", "sig-g", False)],
		),
		(
			# redacted thinking streams no delta
			"anthropic/claude",
			[{"thinking_blocks": [{"type": "redacted_thinking", "data": "enc"}]}],
			[],
			[("", "enc", True)],
		),
	]
	for model, deltas, streamed, blocks in cases:
		_stream(monkeypatch, [*map(_chunk, deltas), _chunk({"content": "answer"}, finish_reason="stop")])
		events = await _collect(LiteLLMModel(model).run(ModelRequest(messages=[])))

		assert [e.type for e in events] == ["thinking_delta"] * len(streamed) + [
			"text_delta",
			"assistant_message",
			"usage",
		], blocks
		assert [e.thinking for e in events[: len(streamed)]] == streamed, blocks
		content = events[-2].content
		assert [(b.thinking, b.thinking_signature, b.redacted) for b in content[:-1]] == blocks
		assert content[-1].text == "answer", blocks


async def test_litellm_non_streaming_keeps_thinking_signatures(monkeypatch):
	cases = [
		(
			{
				"reasoning_content": "plan",
				"thinking_blocks": [{"type": "thinking", "thinking": "plan", "signature": "sig-1"}],
			},
			("plan", "sig-1", False),
		),
		({"thinking_blocks": [{"type": "redacted_thinking", "data": "enc"}]}, ("", "enc", True)),
		# a plain reasoning field carries a signature only when it states one
		({"reasoning_content": "plan"}, ("plan", None, False)),
		({"reasoning": {"content": "plan", "signature": "opaque"}}, ("plan", "opaque", False)),
	]
	for reasoning, thinking in cases:

		async def completion(**kwargs):
			return {
				"id": "resp_1",
				"choices": [{"message": {"content": "answer", **reasoning}, "finish_reason": "stop"}],
				"usage": {"prompt_tokens": 3, "completion_tokens": 5},
			}

		monkeypatch.setattr("litellm.acompletion", completion)
		events = await _collect(LiteLLMModel("anthropic/claude").run(ModelRequest(messages=[], stream=False)))

		content = events[0].content
		assert [b.type for b in content] == ["thinking", "text"], reasoning
		assert (content[0].thinking, content[0].thinking_signature, content[0].redacted) == thinking


def test_litellm_drops_failed_turns_and_the_results_answering_them():
	def turn(content, stop_reason):
		return AssistantMessage(
			content=content,
			api="litellm",
			provider="openai",
			model="openai/gpt",
			stop_reason=stop_reason,
		)

	failed = turn("partial", "error")
	aborted = turn([ToolCall(id="c1", name="read", arguments={"path": "a.txt"})], "aborted")
	repair = ToolResult(tool_call_id="c1", name="read", content="interrupted", is_error=True)

	# a call and its answer must both be dropped
	assert _openai_messages([failed, aborted, repair], LiteLLMModel("openai/gpt"), "system") == [
		{"role": "system", "content": "system"}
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

	wire = _openai_messages(messages, LiteLLMModel("openai/gpt"), "system")

	assert [message["role"] for message in wire] == ["system", "user", "user", "assistant", "tool"]
	assert wire[-1]["content"] == "A"


def test_litellm_marks_cache_breakpoints_from_the_wire_model():
	tools = [
		{"type": "function", "function": {"name": "read", "parameters": {}}},
		{"type": "function", "function": {"name": "bash", "parameters": {}}},
	]
	request = ModelRequest(messages=[UserMessage(content="hi")], tools=tools, system_prompt="system")
	cases = [
		("anthropic/claude", "gateway", True),
		("claude-sonnet-4-20250514", None, True),
		("bedrock/anthropic.claude-3-5-sonnet-20241022-v2:0", None, True),
		("vertex_ai/claude-sonnet-4@20250514", None, True),
		("openrouter/anthropic/claude-sonnet-4", None, True),
		("openrouter/~anthropic/claude-sonnet-latest", None, True),
		("openrouter/google/gemini-2.5-pro", None, True),
		("openrouter/minimax/minimax-m2.5", None, True),
		("azure_ai/claude-sonnet-4-5", None, True),
		("databricks/databricks-claude-sonnet-4", None, True),
		("openai/gpt", None, False),
		("vertex_ai/gemini-2.5-pro", None, False),
		("openrouter/openai/gpt-5", None, False),
		("databricks/databricks-meta-llama-3-3-70b-instruct", None, False),
	]
	for name, provider, caches in cases:
		kwargs = LiteLLMModel(name, provider=provider)._completion_kwargs(request)

		mark = _CACHE if caches else None
		# the system prompt, the last user turn and the last tool
		assert [message.get("cache_control") for message in kwargs["messages"]] == [mark, mark], name
		assert [tool.get("cache_control") for tool in kwargs["tools"]] == [None, mark], name
		if not caches:
			assert kwargs["tools"] is tools, name
	assert all("cache_control" not in tool for tool in tools)

	# a trailing tool result takes the last breakpoint
	call = AssistantMessage(
		content=[ToolCall(id="c1", name="bash", arguments={"command": "ls"})],
		api="litellm",
		provider="anthropic",
		model="anthropic/claude",
	)
	result = ToolResult(tool_call_id="c1", name="bash", content="ok")
	request = ModelRequest(messages=[UserMessage(content="hi"), call, result], system_prompt="system")

	messages = LiteLLMModel("anthropic/claude")._completion_kwargs(request)["messages"]

	assert [(message["role"], message.get("cache_control")) for message in messages] == [
		("system", _CACHE),
		("user", None),
		("assistant", None),
		("tool", _CACHE),
	]


async def test_litellm_usage_maps_cache_tokens_and_the_stream_cost(monkeypatch):
	cases = [
		({"cache_read_input_tokens": 100, "cache_creation_input_tokens": 15}, (100, 15)),
		({"prompt_tokens_details": {"cached_tokens": 40, "cache_creation_tokens": 6}}, (40, 6)),
		({"prompt_tokens_details": {"cached_tokens": 40, "cache_write_tokens": 6}}, (40, 6)),
	]
	for fields, cache in cases:
		usage = _usage_event({"prompt_tokens": 120, "completion_tokens": 5, **fields})
		assert (usage.input_tokens, usage.output_tokens) == (120, 5), fields
		assert (usage.cache_read_tokens, usage.cache_write_tokens) == cache, fields

	# a stream states its cost on the final usage chunk, which has no choices
	_stream(
		monkeypatch,
		[
			_chunk({"content": "hi"}, finish_reason="stop"),
			{"choices": [], "usage": {"prompt_tokens": 1000, "completion_tokens": 50, "cost": 0.002}},
		],
	)
	events = await _collect(LiteLLMModel("openai/gpt-4o").run(ModelRequest(messages=[])))

	assert events[-1].cost == 0.002
