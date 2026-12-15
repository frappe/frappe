"""Where a model name becomes a `Model`.

`get_model` picks by the name's prefix: a registered provider first, else a custom provider
with its `api`. All providers are registered here.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from flow_harness.model.auth import RefreshAuth, register_auth_provider
from flow_harness.model.base import Model, ModelRequest
from flow_harness.model.cancellation import ModelCancelled
from flow_harness.model.errors import ProviderError
from flow_harness.model.mock import MockModel
from flow_harness.model.providers.azure import PREFIX as AZURE
from flow_harness.model.providers.azure import azure_model
from flow_harness.model.providers.builtin import PROVIDERS, provider_model
from flow_harness.model.providers.codex import CodexAuthProvider, CodexModel
from flow_harness.model.providers.grove import grove_model
from flow_harness.model.providers.opencode import PREFIX as OPENCODE_GO
from flow_harness.model.providers.opencode import opencode_go_model
from flow_harness.model.retry import run_with_retries

BuildModel = Callable[..., Model]

# Keyed by the model-name prefix a provider claims (`codex` in `codex/gpt-5`).
_NATIVE_PROVIDERS: dict[str, BuildModel] = {}


def register_provider(model_prefix: str, build_model: BuildModel) -> None:
	_NATIVE_PROVIDERS[model_prefix] = build_model


def registered_providers() -> set[str]:
	"""The provider prefixes Flow knows."""
	return set(_NATIVE_PROVIDERS)


def get_model(
	name: str,
	*,
	api_key: str | None = None,
	api_base: str | None = None,
	headers: dict[str, str] | None = None,
	params: dict[str, Any] | None = None,
	refresh_auth: RefreshAuth | None = None,
	api: str | None = None,
	session_id: str | None = None,
) -> Model:
	"""`api` is the API of an unregistered provider. `session_id` is the chat's id."""
	kwargs: dict[str, Any] = {"api_key": api_key, "api_base": api_base, "headers": headers, "params": params}
	if refresh_auth is not None:
		kwargs["refresh_auth"] = refresh_auth
	if name.startswith(f"{OPENCODE_GO}/"):
		kwargs["session_id"] = session_id
	build_model = _NATIVE_PROVIDERS.get(name.split("/", 1)[0])
	if build_model is not None:
		return build_model(name, **kwargs)
	return provider_model(name, api=api, **kwargs)


register_provider("mock", lambda name, **kwargs: MockModel())
register_provider("codex", CodexModel)
register_provider(OPENCODE_GO, opencode_go_model)
register_provider("grove", grove_model)
register_provider(AZURE, azure_model)
for prefix in PROVIDERS:
	register_provider(prefix, provider_model)
register_auth_provider(CodexAuthProvider())

__all__ = [
	"BuildModel",
	"MockModel",
	"Model",
	"ModelCancelled",
	"ModelRequest",
	"ProviderError",
	"get_model",
	"register_provider",
	"registered_providers",
	"run_with_retries",
]
