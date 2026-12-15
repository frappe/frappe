"""Small built-in provider catalog for credential discovery and login UX, plus the
model catalog read from the bundled list (models.json, written by scripts/update_models.py)."""

from __future__ import annotations

import functools
import json
import os
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal

if TYPE_CHECKING:
	from flow_harness.events import Usage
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


@dataclass(frozen=True)
class ModelFacts:
	context_window: int | None  # tokens of input the model accepts
	max_output_tokens: int | None
	supports_images: bool
	# dollars per million tokens: input, output, cache_read, cache_write
	prices: Mapping[str, float]
	# how thinking is set; None = does not think, empty = thinks, no options listed
	thinking: Sequence[Mapping[str, Any]] | None = None
	# the API a gateway serves this model on
	api: str | None = None

	@property
	def efforts(self) -> list[str]:
		"""The thinking levels the model takes."""
		for option in self.thinking or ():
			if option.get("type") == "effort":
				return list(option["values"])
		return []

	@property
	def can_stop_thinking(self) -> bool:
		return any(option.get("type") == "toggle" for option in self.thinking or ())

	def cost(self, usage: Usage) -> float:
		"""Dollars for one call. `usage.input_tokens` counts the cached tokens too."""
		prices = self.prices
		input_price = prices.get("input", 0)
		fresh = max(0, usage.input_tokens - usage.cache_read_tokens - usage.cache_write_tokens)
		total = (
			fresh * input_price
			+ usage.cache_read_tokens * prices.get("cache_read", input_price)
			+ usage.cache_write_tokens * prices.get("cache_write", input_price)
			+ usage.output_tokens * prices.get("output", 0)
		)
		return total / 1_000_000


def list_models(store: CredentialStore) -> list[ModelInfo]:
	"""The bundled list's models for configured providers only; pickers must still accept
	free text for anything it lacks. Tool-capable models only: the agent loop needs tools.
	Codex is not in the list; live discovery is the only source for it."""
	bundled = _bundled_models()
	models = []
	for provider in configured_providers(store):
		for unprefixed_model_id, row in bundled.get(provider.id, {}).items():
			if not row["tools"]:
				continue
			name = f"{provider.id}/{unprefixed_model_id}"
			models.append(ModelInfo(name=name, provider=provider.id, supports_images=row["images"]))
	return sorted(models, key=lambda model: model.name)


def model_facts(name: str) -> ModelFacts | None:
	"""What the bundled list says about `<provider>/<model id>`; None when it is not listed."""
	provider, _, unprefixed_model_id = name.partition("/")
	if provider == "azure":
		# Azure suggests a deployment name with the model's capitals (DeepSeek-V3.2)
		unprefixed_model_id = unprefixed_model_id.lower()
	row = _bundled_models().get(provider, {}).get(unprefixed_model_id)
	if row is None:
		return None
	return ModelFacts(
		context_window=row["context"],
		max_output_tokens=row["output"],
		supports_images=row["images"],
		prices=row.get("cost", {}),
		thinking=row.get("reasoning"),
		api=row.get("api"),
	)


def bundled_model_ids(provider: str) -> list[str]:
	"""The ids the bundled list has for `provider`, without its prefix."""
	return sorted(_bundled_models().get(provider, {}))


def model_limits(name: str) -> tuple[int | None, int | None]:
	"""(context window, max output). Falls back to the id after the prefix."""
	facts = model_facts(name) or model_facts(name.partition("/")[2])
	if facts is None:
		return None, None
	return facts.context_window, facts.max_output_tokens


def model_supports_images(name: str) -> bool | None:
	"""Best-effort image capability; ``None`` means the model is unknown."""
	prefix, _, remote = name.partition("/")
	if prefix == "mock":
		return False
	if prefix == "codex":
		from flow_harness.model.providers.codex import codex_supports_images

		return codex_supports_images(remote)
	# Only the name's own provider answers: a gateway may serve a familiar model id with
	# other capabilities, so its facts are not borrowed from the vendor's entry. Grove is
	# the exception: it lists a model as <vendor>/<model> and passes the vendor's through.
	facts = model_facts(remote if prefix == "grove" else name)
	return facts.supports_images if facts else None


@functools.cache
def _bundled_models() -> dict[str, dict[str, dict]]:
	"""provider id -> model id -> row, as scripts/update_models.py writes them."""
	with open(os.path.join(os.path.dirname(__file__), "models.json"), encoding="utf-8") as file:
		return json.load(file)
