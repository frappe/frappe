"""Grove, Frappe's AI gateway: one key, the OpenAI API under `/openai/v1` and Anthropic's
under `/anthropic`. Grove lists a model as `<vendor>/<model>` and serves Claude on Anthropic's
API alone, so Claude goes there and every other model to OpenAI's; errors are named Grove's."""

from __future__ import annotations

from typing import Any

from flow_harness.model.anthropic_messages import AnthropicMessagesModel
from flow_harness.model.base import Model
from flow_harness.model.catalog import model_facts
from flow_harness.model.chat_completions import ChatCompletionsModel

PREFIX = "grove"


def grove_route(name: str, api_base: str | None) -> tuple[str, str]:
	"""The LiteLLM model and base for `grove/<model-id>` at the gateway `api_base`."""
	model_id = name.split("/", 1)[1] if "/" in name else ""
	if not model_id or not api_base:
		raise ValueError("Grove models are named `grove/<model-id>` and need the gateway's URL as api_base")
	base = api_base.rstrip("/")
	if is_claude(name):
		return f"anthropic/{model_id}", f"{base}/anthropic"
	return f"openai/{model_id}", f"{base}/openai/v1"


def grove_model(
	name: str,
	*,
	api_key: str | None = None,
	api_base: str | None = None,
	headers: dict[str, str] | None = None,
	params: dict[str, Any] | None = None,
) -> Model:
	_, base = grove_route(name, api_base)
	model_id = name.partition("/")[2]
	build = ChatCompletionsModel
	if is_claude(name):
		build = AnthropicMessagesModel
		# Anthropic's API has no `reasoning_effort`, which a model's params may hold
		params = {key: value for key, value in (params or {}).items() if key != "reasoning_effort"}
	return build(
		name,
		provider=PREFIX,
		model_id=model_id,
		api_base=base,
		api_key=api_key,
		headers=headers,
		params=params,
		# Grove passes the vendor's model through, so its facts are the vendor's
		facts=model_facts(model_id),
	)


def is_claude(name: str) -> bool:
	return name.rpartition("/")[2].startswith("claude")
