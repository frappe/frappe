import pytest

from flow_harness.events import (
	AssistantMessage,
	DisplaySegment,
	ToolCall,
	UserMessage,
)
from flow_harness.model import (
	_NATIVE_PROVIDERS,
	MockModel,
	ModelRequest,
	get_model,
	register_provider,
)
from flow_harness.model.catalog import model_facts, model_limits
from flow_harness.model.discovery import context_window_for
from flow_harness.model.provider_apis.anthropic_messages import AnthropicMessagesModel
from flow_harness.model.provider_apis.chat_completions import (
	ChatCompletionsCompatibility,
	ChatCompletionsModel,
)
from flow_harness.model.provider_apis.gemini import GeminiModel
from flow_harness.model.provider_apis.responses import ResponsesModel
from flow_harness.model.providers.codex import CodexModel
from flow_harness.model.reasoning import reasoning_params
from flow_harness.model.tool_display import (
	extract_tool_call_display_metadata,
	tool_call_display_ready_event,
)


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

	# any other prefix is a server of one's own, which must name its API
	with pytest.raises(ValueError, match="doesn't know the provider 'cohere'"):
		get_model("cohere/command-test", api_key="sk-test", api_base="https://x")


def test_gateway_model_takes_limits_from_the_id_behind_its_prefix(monkeypatch):
	bundled = {"openai": {"gpt-x": {"context": 400_000, "output": 64_000, "images": True, "tools": True}}}
	monkeypatch.setattr("flow_harness.model.catalog._bundled_models", lambda: bundled)

	gateway = get_model("custom/openai/gpt-x", api="chat_completions", api_base="http://gw.test")
	assert (gateway.context_window, gateway.max_output_tokens) == (400_000, 64_000)
	assert context_window_for("custom/openai/gpt-x") == 400_000
	unmapped = get_model("custom/vendor/unmapped", api="chat_completions", api_base="http://gw.test")
	assert unmapped.context_window is None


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
		# a base given is the gateway's versioned root
		("opencode-go/kimi-k3", "https://proxy.test/v1/", chat, "https://proxy.test/v1/chat/completions"),
		("opencode-go/minimax-m3", "https://proxy.test/v1", messages, "https://proxy.test/v1/messages"),
	]
	for name, api_base, build, url in cases:
		model = get_model(name, api_key="sk-go", api_base=api_base)
		assert type(model) is build and model._url == url, (name, api_base)
		assert (model.provider, model.model, model._unprefixed_model_id) == (
			"opencode-go",
			name,
			name.partition("/")[2],
		)
		assert model._facts == model_facts(name)
		assert (
			getattr(model, "_compatibility", ChatCompletionsCompatibility()).max_tokens_field == "max_tokens"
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
		assert (model._url, model._unprefixed_model_id) == (url, name.removeprefix("grove/"))
		assert (model.provider, model.model, model.name) == ("grove", name, name)
		assert (model.context_window, model.max_output_tokens, model.supports_images) == facts, name

	for name, api_base in (("grove", gateway), ("grove/openai/gpt-6-luna", None)):
		with pytest.raises(ValueError, match="grove/<model-id>"):
			get_model(name, api_base=api_base)


def test_azure_serves_a_model_on_its_api_at_the_resources_address(monkeypatch):
	row = {"context": 400_000, "output": 64_000, "images": True, "tools": True}
	bundled = {
		"azure": {
			"gpt-x": {**row, "api": "responses"},
			"grok-x": {**row, "api": "chat_completions"},
			"claude-x": {**row, "api": "anthropic_messages"},
		}
	}
	monkeypatch.setattr("flow_harness.model.catalog._bundled_models", lambda: bundled)
	openai_url, foundry_url = "https://acme.openai.azure.com", "https://acme.services.ai.azure.com"
	openai_headers, anthropic_headers = {"X-Team": "a", "api-key": "key"}, {"X-Team": "a", "x-api-key": "key"}
	for name, api_base, build, url, headers in (
		(
			"azure/gpt-x",
			openai_url,
			ResponsesModel,
			f"{openai_url}/openai/v1/responses",
			openai_headers,
		),
		# whatever path the address carries
		(
			"azure/gpt-x",
			f"{foundry_url}/openai/v1/",
			ResponsesModel,
			f"{foundry_url}/openai/v1/responses",
			openai_headers,
		),
		(
			"azure/grok-x",
			openai_url,
			ChatCompletionsModel,
			f"{openai_url}/openai/v1/chat/completions",
			openai_headers,
		),
		# Claude is at the resource's other address, with Anthropic's own header
		(
			"azure/claude-x",
			openai_url,
			AnthropicMessagesModel,
			f"{foundry_url}/anthropic/v1/messages",
			anthropic_headers,
		),
		# named with capitals, as Azure suggests, it is still the listed model
		(
			"azure/Grok-X",
			openai_url,
			ChatCompletionsModel,
			f"{openai_url}/openai/v1/chat/completions",
			openai_headers,
		),
		# a proxy's address is used as given
		(
			"azure/gpt-x",
			"https://gw.test/v1",
			ResponsesModel,
			"https://gw.test/v1/responses",
			openai_headers,
		),
		(
			"azure/claude-x",
			"https://gw.test",
			AnthropicMessagesModel,
			"https://gw.test/v1/messages",
			anthropic_headers,
		),
	):
		model = get_model(name, api_key=" key\n", api_base=api_base, headers={"X-Team": "a"})
		assert type(model) is build, name
		assert (model._url, model._unprefixed_model_id) == (url, name.removeprefix("azure/")), name
		sent = model._request_headers()
		sent.pop("anthropic-version", None)
		assert sent == headers, name
		assert (model.provider, model.name, model.context_window) == ("azure", name, 400_000)
		# the catalog's own lookups read the same row
		assert model_limits(name)[0] == 400_000, name
		if build is ChatCompletionsModel:
			assert model._compatibility.max_tokens_field == "max_completion_tokens"  # as opencode sends

	# a deployment named otherwise than its model: sent as the request's model, the rest is the model's
	bundled["azure"]["deepseek-v4-x"] = {**row, "api": "chat_completions"}
	params = {"deployment": "prod", "seed": 1}
	for name, build in (
		("azure/gpt-x", ResponsesModel),
		("azure/claude-x", AnthropicMessagesModel),
		("azure/deepseek-v4-x", ChatCompletionsModel),
	):
		named = get_model(name, api_base=openai_url, params=params)
		assert (type(named), named.name, named.context_window) == (build, name, 400_000)
		payload = named._payload(ModelRequest(messages=[UserMessage(content="hi")]), dict(named._params))
		assert (payload["model"], payload["seed"], "deployment" in payload) == ("prod", 1, False)
	assert named._compatibility.requires_reasoning_content  # a rule read from the model's name

	for name, api_base in (("azure", openai_url), ("azure/gpt-x", None)):
		with pytest.raises(ValueError, match="azure/<model>"):
			get_model(name, api_key="key", api_base=api_base)
	# the API of a model the list doesn't have is not guessed
	for name in ("azure/claude-prod", "azure/prod"):
		with pytest.raises(ValueError, match="doesn't know the Azure model"):
			get_model(name, api_key="key", api_base=openai_url)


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
		# a server of one's own under OpenAI's name is asked by chat completions, as it was before
		("openai/gpt-x", "http://gw.test/v1", chat, "http://gw.test/v1/chat/completions", 272_000),
		("openai/qwen-x", "http://gw.test/v1", chat, "http://gw.test/v1/chat/completions", None),
		# one of OpenAI's regions is OpenAI
		(
			"openai/gpt-x",
			"https://eu.api.openai.com/v1",
			responses,
			"https://eu.api.openai.com/v1/responses",
			272_000,
		),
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
		# LiteLLM's names for a server of one's own, kept for the models saved under them
		(
			"custom_openai/openai/gpt-x",
			"http://gw.test/v1",
			chat,
			"http://gw.test/v1/chat/completions",
			272_000,
		),
		("litellm_proxy/m", "http://gw.test", chat, "http://gw.test/chat/completions", None),
		# the whole address given as the base is not doubled
		(
			"custom/unlisted",
			"http://gw.test/v1/chat/completions",
			chat,
			"http://gw.test/v1/chat/completions",
			None,
		),
	]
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
		assert (model._url, model._unprefixed_model_id) == (url, name.partition("/")[2]), name
		assert (model.provider, model.model, model.name) == (name.partition("/")[0], name, name)
		assert (model._api_key, model._headers, model._params) == ("key", {"X-Team": "a"}, {"seed": 1})
		assert model.context_window == context_window, name
		# OpenAI's own models take `max_completion_tokens`, behind a proxy under its name too
		max_tokens_field = "max_completion_tokens" if name == "openai/gpt-x" else "max_tokens"
		compatibility = getattr(model, "_compatibility", ChatCompletionsCompatibility(max_tokens_field))
		assert compatibility.max_tokens_field == max_tokens_field, name

	# a server of one's own has no address but the one given
	for name in ("custom/gpt-x", "deepseek", "custom_openai/gpt-x"):
		with pytest.raises(ValueError, match="<model-id>"):
			get_model(name, api_key="key", api="chat_completions")


def test_every_registered_provider_builds_its_model():
	assert len(_NATIVE_PROVIDERS) == 18, sorted(_NATIVE_PROVIDERS)
	for prefix in _NATIVE_PROVIDERS:
		# Azure builds only a model its list has
		name = "azure/gpt-4o" if prefix == "azure" else f"{prefix}/model-x"
		for level in ("high", "off"):
			params = reasoning_params(name, level)
			model = get_model(name, api_key="k", api_base="https://ai.example.com", params=params)
			model.context_window, model.max_output_tokens, model.supports_images
	own = get_model("acme/model-x", api="responses", api_base="https://ai.example.com")
	own.context_window, reasoning_params("acme/model-x", "high")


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
	for api, build, url in cases:
		model = get_model("acme/openai/gpt-x", api=api, api_key="key", api_base="http://gw.test/v1")
		assert type(model) is build and model._url == url, api
		assert (model.provider, model.model, model._unprefixed_model_id) == (
			"acme",
			"acme/openai/gpt-x",
			"openai/gpt-x",
		)
		# the facts of the id behind the name
		assert model.context_window == 272_000
	assert (
		get_model("acme/m", api="chat_completions", api_base="http://gw.test")._compatibility.max_tokens_field
		== "max_tokens"
	)

	with pytest.raises(ValueError, match="base URL"):
		get_model("acme/gpt-x", api="chat_completions", api_key="key")
	with pytest.raises(ValueError, match="Unknown API 'soap'"):
		get_model("acme/gpt-x", api="soap", api_base="http://gw.test")

	# a registered provider keeps its own API, and one Flow doesn't know must name its API
	assert type(get_model("anthropic/claude-x", api="chat_completions")) is AnthropicMessagesModel
	with pytest.raises(ValueError, match="doesn't know the provider 'acme'"):
		get_model("acme/gpt-x", api_base="http://gw.test")
