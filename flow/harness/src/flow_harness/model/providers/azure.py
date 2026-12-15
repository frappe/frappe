"""Azure (Foundry): one resource and one key, three APIs. OpenAI's two are under `/openai/v1`
at the resource's address; Claude is on Anthropic's, at the resource's `services.ai.azure.com`
address. The bundled list says which API a model is on; one it doesn't list is not guessed.
A deployment named otherwise than its model is given as the `deployment` param."""

from __future__ import annotations

from typing import Any
from urllib.parse import urlsplit

from flow_harness.model.base import Model
from flow_harness.model.catalog import model_facts
from flow_harness.model.provider_apis.anthropic_messages import AnthropicMessagesModel
from flow_harness.model.providers.builtin import APIS

PREFIX = "azure"
# OpenAI's APIs take the key here; `Authorization` is for a signed-in token
KEY_HEADER = "api-key"

_AZURE_HOST_SUFFIXES = (".openai.azure.com", ".cognitiveservices.azure.com", ".services.ai.azure.com")


def azure_model(
	name: str,
	*,
	api_key: str | None = None,
	api_base: str | None = None,
	headers: dict[str, str] | None = None,
	params: dict[str, Any] | None = None,
) -> Model:
	unprefixed_model_id = name.partition("/")[2]
	if not unprefixed_model_id or not api_base:
		raise ValueError("Azure models are named `azure/<model>` and need the resource's URL as api_base")
	params = dict(params or {})
	deployment = params.pop("deployment", None)
	if deployment:
		# sent as the request's model; the client keeps the model's own name for its rules
		params["model"] = deployment
	facts = model_facts(name)
	if facts is None or not facts.api:
		raise ValueError(
			f"Flow doesn't know the Azure model `{unprefixed_model_id}`. Use the model's own name, not its deployment's."
		)
	build = APIS[facts.api]
	if build is AnthropicMessagesModel:
		base = _claude_base(api_base)
	else:
		base = openai_base(api_base)
		if api_key:
			headers = {**(headers or {}), KEY_HEADER: api_key.strip()}
			api_key = None
	return build(
		name,
		provider=PREFIX,
		unprefixed_model_id=unprefixed_model_id,
		api_base=base,
		api_key=api_key,
		headers=headers,
		params=params,
		facts=facts,
	)


def openai_base(api_base: str) -> str:
	"""Where the resource serves OpenAI's APIs. An address that is not Azure's own, such as a
	proxy's, is used as given."""
	host = _azure_host(api_base)
	return f"https://{host}/openai/v1" if host else api_base


def _claude_base(api_base: str) -> str:
	host = _azure_host(api_base)
	if host is None:
		return api_base
	resource = host.partition(".")[0]
	return f"https://{resource}.services.ai.azure.com/anthropic"


def _azure_host(api_base: str) -> str | None:
	host = urlsplit(api_base).hostname or ""
	return host if host.endswith(_AZURE_HOST_SUFFIXES) else None
