"""The model catalog: configured-provider filtering and the bundled list."""

import importlib.util
from pathlib import Path

import pytest

from flow_harness.events import Usage
from flow_harness.model import catalog
from flow_harness.model.catalog import (
	PROVIDERS,
	ModelFacts,
	ModelInfo,
	configured_providers,
	list_models,
	model_facts,
	model_limits,
	model_supports_images,
)
from flow_harness.model.credentials import CredentialStore, OAuthCredential

SCRIPT = Path(__file__).parent.parent / "scripts" / "update_models.py"
BUNDLED = {
	"openai": {
		"gpt-4o": {"context": 128_000, "output": 16_384, "images": True, "tools": True},
		"text-embedding-3-small": {"context": 8191, "output": 1536, "images": False, "tools": False},
	},
	"anthropic": {
		"claude-sonnet-4": {
			"context": 200_000,
			"output": 64_000,
			"images": True,
			"tools": True,
			"cost": {"input": 3, "output": 15},
		}
	},
	"gemini": {"gemini-2.0-flash": {"context": 1_048_576, "output": 8192, "images": True, "tools": True}},
	"openrouter": {
		"acme/m": {"context": 32_000, "output": None, "images": False, "tools": True},
		"acme/thinker": {"context": 32_000, "output": None, "images": False, "tools": True, "reasoning": []},
	},
}


@pytest.fixture
def bare_env(monkeypatch):
	"""No provider API key leaks in from the developer's environment."""
	for provider in PROVIDERS:
		for name in provider.api_key_envs:
			monkeypatch.delenv(name, raising=False)
	monkeypatch.setattr(catalog, "_bundled_models", lambda: BUNDLED)


def _store(tmp_path) -> CredentialStore:
	return CredentialStore(str(tmp_path / "credentials.json"))


def test_only_configured_providers_contribute_models(tmp_path, bare_env, monkeypatch):
	store = _store(tmp_path)
	assert configured_providers(store) == []
	assert list_models(store) == []

	# native providers are covered only by live discovery, not the static catalog
	store.set_oauth("codex", OAuthCredential(access="a", refresh="r", expires=1))
	assert [provider.id for provider in configured_providers(store)] == ["codex"]
	assert list_models(store) == []

	monkeypatch.setenv("OPENAI_API_KEY", "k")
	assert [provider.id for provider in configured_providers(store)] == ["openai", "codex"]
	# prefixed, tool-capable, no other providers
	assert list_models(store) == [ModelInfo(name="openai/gpt-4o", provider="openai", supports_images=True)]

	# stored keys count too
	store.set_api_key("anthropic", "k")
	store.set_api_key("gemini", "k")
	assert [(model.name, model.provider) for model in list_models(store)] == [
		("anthropic/claude-sonnet-4", "anthropic"),
		("gemini/gemini-2.0-flash", "gemini"),
		("openai/gpt-4o", "openai"),
	]


def test_facts_come_from_the_bundled_list(bare_env):
	assert model_facts("openai/gpt-4o") == ModelFacts(128_000, 16_384, supports_images=True, prices={})
	assert model_facts("anthropic/claude-sonnet-4").prices == {"input": 3, "output": 15}
	assert model_facts("openai/gpt-unlisted") is None
	assert model_facts("acme/m") is None  # another provider's entry
	# a model listed as thinking, with no word on how, is not one that does not think
	assert model_facts("openrouter/acme/thinker").thinking == []
	assert model_facts("openrouter/acme/m").thinking is None

	assert model_limits("openai/gpt-4o") == (128_000, 16_384)
	assert model_limits("openrouter/acme/m") == (32_000, None)
	assert model_limits("openai/gpt-unlisted") == (None, None)
	# a gateway reads the id behind its prefix
	assert model_limits("custom/openai/gpt-4o") == (128_000, 16_384)
	assert model_limits("custom/vendor/unlisted") == (None, None)
	assert model_limits("grove/claude-sonnet-4") == (None, None)  # a bare id names no provider

	assert model_supports_images("anthropic/claude-sonnet-4") is True
	assert model_supports_images("openrouter/acme/m") is False
	assert model_supports_images("openai/gpt-unlisted") is None
	# but a gateway may serve a familiar id with other capabilities
	assert model_supports_images("custom/openai/gpt-4o") is None
	# except Grove, which passes the vendor's model through
	assert model_supports_images("grove/openai/gpt-4o") is True
	assert model_supports_images("grove/openai/gpt-unlisted") is None


def test_a_call_costs_what_the_list_prices_say():
	usage = Usage(
		input_tokens=1_000_000, output_tokens=100_000, cache_read_tokens=400_000, cache_write_tokens=100_000
	)

	def cost(prices):
		return ModelFacts(None, None, supports_images=False, prices=prices).cost(usage)

	# 500k fresh input, 400k read from the cache, 100k written to it, 100k output
	assert cost({"input": 2, "output": 10, "cache_read": 0.2, "cache_write": 2.5}) == pytest.approx(2.33)
	# a cached token without its own price costs what any input token does
	assert cost({"input": 2, "output": 10}) == pytest.approx(3)
	assert cost({}) == 0
	# counts that do not add up never make a call cost less than nothing
	odd = Usage(input_tokens=10, cache_read_tokens=20)
	assert ModelFacts(None, None, supports_images=False, prices={"input": 2, "cache_read": 0}).cost(odd) == 0


@pytest.fixture
def script():
	spec = importlib.util.spec_from_file_location("update_models", SCRIPT)
	module = importlib.util.module_from_spec(spec)
	spec.loader.exec_module(module)
	return module


def test_the_refresh_script_maps_a_models_dev_row(script):
	assert script._models_dev_row(
		{
			"limit": {"context": 400_000, "input": 272_000, "output": 128_000},
			"modalities": {"input": ["text", "image"]},
			"tool_call": True,
			"reasoning": True,
			"reasoning_options": [{"type": "effort", "values": ["low", "high"]}],
			"cost": {"input": 1.25, "output": 10, "cache_read": 0.125, "tiers": []},
		}
	) == {
		"context": 272_000,  # the input cap, not the whole window
		"output": 128_000,
		"images": True,
		"tools": True,
		"reasoning": [{"type": "effort", "values": ["low", "high"]}],
		"cost": {"input": 1.25, "output": 10, "cache_read": 0.125},
	}
	assert script._models_dev_row({"limit": {"context": 0, "output": 0}}) == {
		"context": None,
		"output": None,
		"images": False,
		"tools": False,
	}


def test_the_refresh_script_maps_an_openrouter_row(script):
	assert script._openrouter_row(
		{
			"context_length": 1_000_000,
			"top_provider": {"context_length": 200_000, "max_completion_tokens": 64_000},
			"architecture": {"input_modalities": ["text", "image", "file"]},
			"supported_parameters": ["tools", "reasoning"],
			"reasoning": {"mandatory": False, "supported_efforts": ["high", "low", "none"]},
			"pricing": {"prompt": "0.000003", "completion": "0.000015", "input_cache_read": "0.0000003"},
		}
	) == {
		"context": 200_000,  # what the provider behind the model accepts
		"output": 64_000,
		"images": True,
		"tools": True,
		"reasoning": [{"type": "toggle"}, {"type": "effort", "values": ["none", "low", "high"]}],
		"cost": {"input": 3.0, "output": 15.0, "cache_read": 0.3},  # per million tokens
	}
	assert script._openrouter_row({"context_length": 8192, "supported_parameters": ["reasoning"]}) == {
		"context": 8192,
		"output": None,
		"images": False,
		"tools": False,
		"reasoning": [],
	}


def test_the_refresh_script_drops_and_fixes_what_the_sources_get_wrong(script):
	def models(*ids, **fields):
		limit = {"context": 922_000, "output": 272_000}
		return {"models": {model_id: {"limit": limit, **fields} for model_id in ids}}

	models_dev = {source: models("m") for source in script.MODELS_DEV_PROVIDERS.values()}
	models_dev["openai"] = models("gpt-5.6", "gpt-5-pro", "gpt-6-luna", "gpt-5.4-pro")
	models_dev["openai"]["models"]["text-embedding-3-small"] = {"type": "embedding"}
	models_dev["azure"] = models("gpt-6-luna")
	models_dev["groq"]["models"]["shut-down"] = {"status": "deprecated"}
	models_dev["mistral"]["models"]["retiring"] = {"status": "deprecated"}
	models_dev["openrouter"] = {"models": {"openai/gpt-5": {"limit": {"context": 400_000, "input": 272_000}}}}
	openrouter = [
		{"id": "acme/m", "context_length": 32_000},
		{"id": "openai/gpt-5", "context_length": 400_000},
		{"id": "openai/gpt-6-luna", "context_length": 1_050_000},
		{"id": "openrouter/auto", "context_length": 2_000_000, "pricing": {"prompt": "-1"}},
	]

	listed = script.build(models_dev, openrouter)

	assert set(listed) == {*script.MODELS_DEV_PROVIDERS, "openrouter"}
	assert "m" in listed["gemini"]  # models.dev calls it google
	assert set(listed["openai"]) == {"gpt-5-pro", "gpt-6-luna", "gpt-5.4-pro"}  # no dead alias, chat only
	assert listed["openai"]["gpt-5-pro"]["output"] == 128_000
	assert listed["openai"]["gpt-6-luna"]["context"] == 272_000  # kept under OpenAI's long-context price
	assert listed["openai"]["gpt-5.4-pro"]["context"] == 922_000
	assert set(listed["groq"]) == {"m"}  # deprecated there means shut down
	assert set(listed["mistral"]) == {"m", "retiring"}  # elsewhere it still works
	assert set(listed["openrouter"]) == {"acme/m", "openai/gpt-5", "openai/gpt-6-luna"}  # no router
	assert listed["openrouter"]["acme/m"]["context"] == 32_000
	assert listed["openrouter"]["openai/gpt-5"]["context"] == 272_000  # models.dev's input cap
	assert listed["openrouter"]["openai/gpt-6-luna"]["context"] == 272_000  # the same price rule
	assert listed["azure"]["gpt-6-luna"]["context"] == 272_000


def test_the_refresh_script_names_the_api_of_each_azure_model(script):
	served = {
		"gpt-x": {},
		"grok-x": {"provider": {"shape": "completions"}},
		"deepseek-x": {"provider": {"npm": "@ai-sdk/openai-compatible"}},
		"deepseek-v4-x": {
			"provider": {"shape": "completions"},
			"reasoning": True,
			"reasoning_options": [{"type": "effort", "values": ["none", "low", "high", "max"]}],
		},
		"claude-x": {
			"provider": {"npm": "@ai-sdk/anthropic"},
			"reasoning": True,
			"reasoning_options": [{"type": "effort", "values": ["low"]}],
		},
	}
	models_dev = {source: {"models": {}} for source in script.MODELS_DEV_PROVIDERS.values()}
	priced = {model_id: {"cost": {"input": 2}, **model} for model_id, model in served.items()}
	models_dev["azure"] = {"models": priced}
	models_dev["openrouter"] = {"models": {}}

	listed = script.build(models_dev, [])["azure"]

	assert {model_id: row["api"] for model_id, row in listed.items()} == {
		"gpt-x": "responses",
		"grok-x": "chat_completions",
		"deepseek-x": "chat_completions",
		"deepseek-v4-x": "chat_completions",
		"claude-x": "anthropic_messages",
	}
	assert listed["gpt-x"]["cost"] == {"input": 2}  # priced, unlike a subscription
	# Azure refuses DeepSeek's own "max"
	assert listed["deepseek-v4-x"]["reasoning"] == [{"type": "effort", "values": ["none", "low", "high"]}]


def test_the_bundled_list_is_well_formed():
	bundled = catalog._bundled_models()

	# Azure needs its resource's address, which the flow server's own settings do not store yet
	assert set(bundled) == {provider.id for provider in PROVIDERS} - {"codex"} | {"azure"}
	for provider, models in bundled.items():
		assert models, provider
		for unprefixed_model_id, row in models.items():
			where = f"{provider}/{unprefixed_model_id}"
			assert {"context", "output", "images", "tools"} <= set(row), where
			assert type(row["images"]) is bool and type(row["tools"]) is bool, where
			for limit in (row["context"], row["output"]):
				assert limit is None or (type(limit) is int and limit > 0), where
			assert all(price >= 0 for price in row.get("cost", {}).values()), where
