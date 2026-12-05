"""Small built-in provider catalog for credential discovery and login UX, plus the
runtime model catalog derived from litellm's cost table."""

from __future__ import annotations

import functools
import importlib.util
import json
import os
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

import httpx

if TYPE_CHECKING:
	from flow_harness.model.credentials import CredentialStore

AuthMethod = Literal["api_key", "oauth"]


@dataclass(frozen=True)
class ProviderSpec:
	id: str
	display_name: str
	model_prefixes: tuple[str, ...]
	api_key_envs: tuple[str, ...] = ()
	auth_methods: tuple[AuthMethod, ...] = ("api_key",)


PROVIDERS = (
	ProviderSpec("openai", "OpenAI API", ("openai",), ("OPENAI_API_KEY",)),
	ProviderSpec("anthropic", "Anthropic", ("anthropic",), ("ANTHROPIC_API_KEY",)),
	ProviderSpec(
		"gemini",
		"Google Gemini",
		("gemini",),
		("GEMINI_API_KEY", "GOOGLE_API_KEY"),
	),
	ProviderSpec("openrouter", "OpenRouter", ("openrouter",), ("OPENROUTER_API_KEY",)),
	ProviderSpec("xai", "xAI", ("xai",), ("XAI_API_KEY",)),
	ProviderSpec("groq", "Groq", ("groq",), ("GROQ_API_KEY",)),
	ProviderSpec("deepseek", "DeepSeek", ("deepseek",), ("DEEPSEEK_API_KEY",)),
	ProviderSpec("mistral", "Mistral", ("mistral",), ("MISTRAL_API_KEY",)),
	ProviderSpec("cerebras", "Cerebras", ("cerebras",), ("CEREBRAS_API_KEY",)),
	ProviderSpec("codex", "OpenAI Codex subscription", ("codex",), auth_methods=("oauth",)),
	ProviderSpec(
		"opencode-go",
		"OpenCode Go subscription",
		("opencode-go",),
		("OPENCODE_API_KEY",),
	),
)

_PROVIDERS_BY_ID = {provider.id: provider for provider in PROVIDERS}
_PROVIDERS_BY_MODEL_PREFIX = {
	prefix: provider for provider in PROVIDERS for prefix in provider.model_prefixes
}


def get_provider(provider_id: str) -> ProviderSpec | None:
	return _PROVIDERS_BY_ID.get(provider_id)


def provider_label(provider_id: str) -> str:
	"""A provider as people name it: its display name, else its id."""
	provider = get_provider(provider_id)
	return provider.display_name if provider else provider_id


def provider_for_model(model: str) -> ProviderSpec | None:
	return _PROVIDERS_BY_MODEL_PREFIX.get(model.split("/", 1)[0])


def configured_env(provider: ProviderSpec) -> str | None:
	"""The name of the first of the provider's API-key env vars that is set, if any."""
	return next((name for name in provider.api_key_envs if os.environ.get(name)), None)


def configured_providers(store: CredentialStore) -> list[ProviderSpec]:
	"""Providers usable right now: a stored credential or an API-key env var."""
	stored = {entry.provider_id for entry in store.list()}
	return [
		provider for provider in PROVIDERS if provider.id in stored or configured_env(provider) is not None
	]


@dataclass(frozen=True)
class ModelInfo:
	name: str  # flow model name, e.g. "anthropic/claude-sonnet-4"
	provider: str  # provider id
	supports_images: bool | None = None
	display_name: str | None = None  # the provider's own name, e.g. "Anthropic: Claude Sonnet 4"


def list_models(store: CredentialStore) -> list[ModelInfo]:
	"""The model catalog for configured providers only. Derived at runtime, so there is
	no curated list to maintain; pickers must still accept free text for anything the
	filters miss. Native providers (codex, opencode-go) have no litellm entries — live
	discovery is the only source for them."""
	configured = {provider.id for provider in configured_providers(store)}
	models: dict[str, str] = {}
	for name, provider_id in _litellm_chat_models():
		if provider_id in configured:
			models.setdefault(name, provider_id)
	return [
		ModelInfo(name=name, provider=provider, supports_images=model_supports_images(name))
		for name, provider in sorted(models.items())
	]


def model_supports_images(name: str) -> bool | None:
	"""Best-effort image capability; ``None`` means the model is unknown."""
	prefix, _, remote = name.partition("/")
	if prefix == "mock":
		return False
	if prefix == "codex":
		from flow_harness.model.providers.codex import codex_supports_images

		return codex_supports_images(remote)
	if prefix == "opencode-go":
		from flow_harness.model.providers.opencode import opencode_go_supports_images

		return opencode_go_supports_images(remote)
	provider = _PROVIDERS_BY_MODEL_PREFIX.get(prefix)
	if provider is None:
		# A custom gateway may expose a familiar remote model id with different
		# capabilities; provider metadata cannot safely be borrowed across surfaces.
		return None
	try:
		# LiteLLM returns False for unknown names as well as known text-only models.
		# Read explicit catalog metadata first; unlike ``get_model_info``, this is not
		# affected by LiteLLM's alias/cache resolution.
		for candidate in (name, remote):
			spec = model_cost().get(candidate)
			# a gateway's remote id may be another provider's key, as deepseek/x in openrouter/deepseek/x
			if not isinstance(spec, dict) or spec.get("litellm_provider") != provider.id:
				continue
			return spec.get("supports_vision") is True
		return None
	except Exception:
		return None


def _litellm_chat_models() -> Iterator[tuple[str, str]]:
	"""(flow model name, provider id) pairs from `litellm.model_cost`. Chat models with
	function calling only — the agent loop needs tools. `ft:` fine-tune templates are
	placeholders, not callable ids."""
	for key, spec in model_cost().items():
		if not isinstance(spec, dict):
			continue
		if spec.get("mode") != "chat" or not spec.get("supports_function_calling"):
			continue
		if key.startswith("ft:"):
			continue
		provider_id = spec.get("litellm_provider")
		if provider_id not in _PROVIDERS_BY_ID:
			continue
		name = key if key.split("/", 1)[0] == provider_id else f"{provider_id}/{key}"
		yield name, provider_id


# Model name prefixes whose limits and capabilities litellm reads from its table alone, so the
# table answers for them without importing litellm.
TABLE_PROVIDERS = frozenset({"openai", "grove"})


def model_cost() -> dict[str, Any]:
	"""litellm's model table, without importing litellm when it is not loaded yet: the same
	URL and fallback litellm uses, read once. The import alone costs ~170 MB."""
	litellm = sys.modules.get("litellm")
	if litellm is not None and isinstance(getattr(litellm, "model_cost", None), dict):
		return litellm.model_cost
	return _model_cost_table()


def model_info(name: str) -> dict[str, Any] | None:
	"""A model's entry by its key, or by the id behind a prefix that names its provider."""
	table = model_cost()
	spec = table.get(name)
	if spec is None and "/" in name:
		prefix, _, rest = name.partition("/")
		spec = table.get(rest)
		# Grove passes the vendor's id through; any other prefix must name the entry's provider
		if isinstance(spec, dict) and prefix != "grove" and spec.get("litellm_provider") != prefix:
			spec = None
	return spec if isinstance(spec, dict) else None


@functools.cache
def _model_cost_table() -> dict[str, Any]:
	if os.getenv("LITELLM_LOCAL_MODEL_COST_MAP", "").lower() != "true":
		url = os.getenv(
			"LITELLM_MODEL_COST_MAP_URL",
			"https://raw.githubusercontent.com/BerriAI/litellm/main/model_prices_and_context_window.json",
		)
		try:
			table = httpx.get(url, timeout=5).raise_for_status().json()
			if isinstance(table, dict) and table:
				return table
		except (httpx.HTTPError, ValueError):
			pass
	spec = importlib.util.find_spec("litellm")
	if spec is None or not spec.submodule_search_locations:
		return {}
	path = Path(spec.submodule_search_locations[0], "model_prices_and_context_window_backup.json")
	return json.loads(path.read_text())


def load_litellm():
	"""litellm, imported on first use: it is most of the server's memory, and a bench
	that never runs a model never pays for it."""
	# this can run in a worker thread: litellm 1.104+ breaks when another thread logs during its import
	import litellm

	# silence the "Provider List / Give Feedback" lines litellm prints on errors
	litellm.suppress_debug_info = True
	return litellm
