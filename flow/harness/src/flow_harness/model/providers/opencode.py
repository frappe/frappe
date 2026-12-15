"""OpenCode Go (https://opencode.ai/go) - an API-key subscription gateway.

One key, four APIs. The bundled list says which API each model is on.
"""

from __future__ import annotations

import uuid
from typing import Any

from flow_harness.model.base import Model
from flow_harness.model.catalog import model_facts
from flow_harness.model.provider_apis.anthropic_messages import AnthropicMessagesModel
from flow_harness.model.provider_apis.chat_completions import ChatCompletionsModel
from flow_harness.model.provider_apis.gemini import GeminiModel
from flow_harness.model.provider_apis.provider_api import ProviderApiModel
from flow_harness.model.provider_apis.responses import ResponsesModel

PREFIX = "opencode-go"
# required by the gateway; groups a chat's requests
SESSION_HEADER = "x-opencode-session"
# lists the models
BASE_URL = "https://opencode.ai/zen/go/v1"
# answers; each API has its own path under this
INFERENCE_URL = "https://opencode.ai/inference/go"

_API_PATHS: dict[type[ProviderApiModel], str] = {
	ChatCompletionsModel: "/openai/v1",
	ResponsesModel: "/openai/v1",
	AnthropicMessagesModel: "/anthropic",
	GeminiModel: "/google/v1beta",
}
_APIS = {build.api: build for build in _API_PATHS}


def opencode_go_model(
	name: str,
	*,
	api_key: str | None = None,
	api_base: str | None = None,
	headers: dict[str, str] | None = None,
	params: dict[str, Any] | None = None,
	session_id: str | None = None,
) -> Model:
	unprefixed_model_id = name.split("/", 1)[1] if "/" in name else ""
	if not unprefixed_model_id:
		raise ValueError("OpenCode Go models are named `opencode-go/<model-id>`")
	facts = model_facts(name)
	# unlisted models use chat completions
	build = _APIS.get(facts.api if facts else None, ChatCompletionsModel)
	given = [*(headers or {}), *((params or {}).get("headers") or {})]
	if SESSION_HEADER not in {key.lower() for key in given}:
		# the chat's id, else a new one (as opencode does)
		headers = {**(headers or {}), SESSION_HEADER: session_id or uuid.uuid4().hex}
	return build(
		name,
		provider=PREFIX,
		unprefixed_model_id=unprefixed_model_id,
		# a given base is the versioned root
		api_base=api_base or f"{INFERENCE_URL}{_API_PATHS[build]}",
		api_key=api_key,
		headers=headers,
		params=params,
		facts=facts,
	)
