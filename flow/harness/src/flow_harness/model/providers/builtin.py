"""Providers that need only an address and a key. Models are named `<provider>/<model-id>`."""

from __future__ import annotations

from typing import Any
from urllib.parse import urlsplit

from flow_harness.model.base import Model
from flow_harness.model.catalog import model_facts
from flow_harness.model.provider_apis.anthropic_messages import AnthropicMessagesModel
from flow_harness.model.provider_apis.chat_completions import ChatCompletionsModel
from flow_harness.model.provider_apis.gemini import GeminiModel
from flow_harness.model.provider_apis.provider_api import ProviderApiModel
from flow_harness.model.provider_apis.responses import ResponsesModel

APIS: dict[str, type[ProviderApiModel]] = {
	build.api: build for build in (ChatCompletionsModel, AnthropicMessagesModel, ResponsesModel, GeminiModel)
}

OPENAI_HOST = "api.openai.com"
# provider -> (API, default address)
PROVIDERS: dict[str, tuple[str, str | None]] = {
	"openai": ("responses", f"https://{OPENAI_HOST}/v1"),
	"anthropic": ("anthropic_messages", "https://api.anthropic.com"),
	"gemini": ("gemini", "https://generativelanguage.googleapis.com/v1beta"),
	"deepseek": ("chat_completions", "https://api.deepseek.com"),
	"groq": ("chat_completions", "https://api.groq.com/openai/v1"),
	"cerebras": ("chat_completions", "https://api.cerebras.ai/v1"),
	"xai": ("chat_completions", "https://api.x.ai/v1"),
	"openrouter": ("chat_completions", "https://openrouter.ai/api/v1"),
	"mistral": ("chat_completions", "https://api.mistral.ai/v1"),
	"ollama": ("chat_completions", "http://localhost:11434"),
	"ollama_chat": ("chat_completions", "http://localhost:11434"),
	# LiteLLM's names for a server of one's own, kept for the models saved under them
	"custom_openai": ("chat_completions", None),
	"litellm_proxy": ("chat_completions", None),
}


def provider_model(
	name: str,
	*,
	api: str | None = None,
	api_key: str | None = None,
	api_base: str | None = None,
	headers: dict[str, str] | None = None,
	params: dict[str, Any] | None = None,
) -> Model:
	"""`api` is for a custom provider, which must give its address."""
	provider, _, unprefixed_model_id = name.partition("/")
	api, base = provider_address(name, api, api_base)
	# fall back to the id after the prefix (custom/openai/gpt-x)
	facts = model_facts(name) or model_facts(unprefixed_model_id)
	return APIS[api](
		name,
		provider=provider,
		unprefixed_model_id=unprefixed_model_id,
		api_base=base,
		api_key=api_key,
		headers=headers,
		params=params,
		facts=facts,
	)


def provider_address(name: str, api: str | None, api_base: str | None) -> tuple[str, str]:
	"""(API, base URL) of `<provider>/<model-id>`; `api` is a custom provider's."""
	provider, _, unprefixed_model_id = name.partition("/")
	api = builtin_api(provider, api_base) or api
	base = api_base or PROVIDERS.get(provider, (None, None))[1]
	if api is None:
		raise ValueError(f"Flow doesn't know the provider {provider!r}: give a server of your own its API")
	if api not in APIS:
		raise ValueError(f"Unknown API {api!r}: use one of {', '.join(APIS)}")
	if not unprefixed_model_id or not base:
		raise ValueError(f"{provider} models are named `{provider}/<model-id>` and need a base URL")
	if provider.startswith("ollama"):
		# Ollama's OpenAI API is under /v1
		root = base.rstrip("/").removesuffix("/chat/completions").removesuffix("/v1").removesuffix("/api")
		base = f"{root}/v1"
	return api, base


def builtin_api(provider: str, api_base: str | None) -> str | None:
	"""The API a listed provider is asked by at `api_base`; None for one Flow doesn't list."""
	if provider == "openai" and api_base and not _is_openai_address(api_base):
		return "chat_completions"
	return PROVIDERS.get(provider, (None, None))[0]


def _is_openai_address(api_base: str) -> bool:
	"""OpenAI's own address, or one of its regions' (eu.api.openai.com)."""
	host = urlsplit(api_base).hostname or ""
	return host == OPENAI_HOST or host.endswith(f".{OPENAI_HOST}")
