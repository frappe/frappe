"""Rewrite the bundled model list: `uv run python scripts/update_models.py`.

Facts come from models.dev; OpenRouter's come from its own, fuller list. The fixes below are
what models.dev gets wrong or Flow chooses otherwise, after pi's catalog:
https://github.com/badlogic/pi-mono/tree/main/packages/ai/catalog
"""

from __future__ import annotations

import json
from pathlib import Path

import httpx

MODELS_DEV = "https://models.dev/api.json"
OPENROUTER = "https://openrouter.ai/api/v1/models"
TARGET = Path(__file__).parent.parent / "src" / "flow_harness" / "model" / "models.json"
# Flow's provider id -> models.dev's
MODELS_DEV_PROVIDERS = {
	"openai": "openai",
	"anthropic": "anthropic",
	"gemini": "google",
	"xai": "xai",
	"groq": "groq",
	"deepseek": "deepseek",
	"mistral": "mistral",
	"cerebras": "cerebras",
	"azure": "azure",
	"opencode-go": "opencode-go",
}
# subscriptions: no per-token prices
GATEWAYS = {"opencode-go"}
# the API each model is served on, from models.dev's client package
APIS = {
	"@ai-sdk/openai": "responses",
	"@ai-sdk/anthropic": "anthropic_messages",
	"@ai-sdk/google": "gemini",
}
DROPPED = {
	"openai": {"gpt-5.6"},  # an alias the API rejects
	"xai": {"grok-4.20-0309-non-reasoning", "grok-4.20-0309-reasoning"},  # retired
}
# models.dev marks Groq's models deprecated only once Groq has shut them down
DROPS_DEPRECATED = {"groq"}
# OpenAI bills a prompt above 272k input tokens at 2x input and 1.5x output, so these stay under it
OPENAI_SHORT_CONTEXT = (
	"gpt-5.4",
	"gpt-5.5",
	"gpt-5.6-sol",
	"gpt-5.6-terra",
	"gpt-5.6-luna",
	"gpt-6-astra",
	"gpt-6-sol",
	"gpt-6-luna",
	"gpt-6.1-sol",
	"gpt-6.1-terra",
	"gpt-6.2-astra",
	"gpt-6.2-sol",
)
SHORT_CONTEXT = {"context": 272_000}
FIXES = {
	"openai": {
		# models.dev repeats the input cap as the output limit
		"gpt-5-pro": {"output": 128_000},
		**{model_id: SHORT_CONTEXT for model_id in OPENAI_SHORT_CONTEXT},
	},
	# OpenRouter and Azure pass the same billing on
	"openrouter": {f"openai/{model_id}": SHORT_CONTEXT for model_id in OPENAI_SHORT_CONTEXT},
	"azure": {model_id: SHORT_CONTEXT for model_id in OPENAI_SHORT_CONTEXT},
}
COST_KEYS = ("input", "output", "cache_read", "cache_write")
# our cost key -> OpenRouter's, which prices one token
OPENROUTER_COST_KEYS = {
	"input": "prompt",
	"output": "completion",
	"cache_read": "input_cache_read",
	"cache_write": "input_cache_write",
}
EFFORTS = ("none", "minimal", "low", "medium", "high", "xhigh", "max")


def main() -> None:
	listed = build(_get(MODELS_DEV), _get(OPENROUTER)["data"])
	providers = []
	for provider, models in listed.items():
		# one model per line, so a refresh reads as a diff
		rows = [f"\t\t{json.dumps(model_id)}: {json.dumps(models[model_id])}" for model_id in sorted(models)]
		providers.append(f"\t{json.dumps(provider)}: {{\n" + ",\n".join(rows) + "\n\t}")
	TARGET.write_text("{\n" + ",\n".join(providers) + "\n}\n", encoding="utf-8")


def build(models_dev: dict, openrouter: list[dict]) -> dict[str, dict[str, dict]]:
	"""provider id -> model id -> row."""
	listed = {}
	for provider, source in MODELS_DEV_PROVIDERS.items():
		listed[provider] = {}
		for model_id, model in models_dev[source]["models"].items():
			if _is_listed(provider, model_id, model):
				row = _models_dev_row(model)
				if provider in GATEWAYS:
					row.pop("cost", None)
					api = APIS.get((model.get("provider") or {}).get("npm"))
					if api:
						row["api"] = api
				if provider == "azure":
					row["api"] = _azure_api(model)
				listed[provider][model_id] = row
	for model_id, row in listed["azure"].items():
		if "deepseek-v4" in model_id and "reasoning" in row:
			# Azure refuses DeepSeek's own "max" (pi)
			row["reasoning"] = [_without_max(option) for option in row["reasoning"]]
	listed["openrouter"] = _openrouter_rows(openrouter, models_dev["openrouter"]["models"])
	for provider, fixes in FIXES.items():
		for model_id, fix in fixes.items():
			if model_id in listed[provider]:
				listed[provider][model_id].update(fix)
	return listed


def _get(url: str) -> dict:
	return httpx.get(url, timeout=60, follow_redirects=True).raise_for_status().json()


def _is_listed(provider: str, model_id: str, model: dict) -> bool:
	"""Chat models the provider still serves; image, speech and embedding models are left out."""
	if model.get("type", "chat") != "chat" or model_id in DROPPED.get(provider, ()):
		return False
	return not (provider in DROPS_DEPRECATED and model.get("status") == "deprecated")


def _azure_api(model: dict) -> str:
	"""Azure serves a model on the Responses API unless models.dev says otherwise."""
	client = model.get("provider") or {}
	if client.get("shape") == "completions" or client.get("npm") == "@ai-sdk/openai-compatible":
		return "chat_completions"
	return APIS.get(client.get("npm"), "responses")


def _without_max(option: dict) -> dict:
	if option["type"] != "effort":
		return option
	return {**option, "values": [level for level in option["values"] if level != "max"]}


def _models_dev_row(model: dict) -> dict:
	limit = model.get("limit") or {}
	row = {
		# a model with a separate input cap (GPT-5: 272k of 400k) fills up at the cap
		"context": limit.get("input") or limit.get("context") or None,
		"output": limit.get("output") or None,
		"images": "image" in (model.get("modalities") or {}).get("input", []),
		"tools": bool(model.get("tool_call")),
	}
	if model.get("reasoning"):
		row["reasoning"] = model.get("reasoning_options") or []
	if model.get("cost"):
		row["cost"] = {key: model["cost"][key] for key in COST_KEYS if key in model["cost"]}
	return row


def _openrouter_rows(openrouter: list[dict], models_dev: dict) -> dict[str, dict]:
	rows = {}
	for model in openrouter:
		# a router is priced at -1: its limits and prices are those of the model it picks
		if float((model.get("pricing") or {}).get("prompt", 0)) < 0:
			continue
		row = _openrouter_row(model)
		# OpenRouter states the whole window; models.dev knows the input cap inside it
		input_cap = ((models_dev.get(model["id"]) or {}).get("limit") or {}).get("input")
		if input_cap and row["context"]:
			row["context"] = min(row["context"], input_cap)
		rows[model["id"]] = row
	return rows


def _openrouter_row(model: dict) -> dict:
	"""The same row from OpenRouter's own entry, thinking options in models.dev's shape."""
	top = model.get("top_provider") or {}
	parameters = model.get("supported_parameters") or []
	row = {
		"context": top.get("context_length") or model.get("context_length") or None,
		"output": top.get("max_completion_tokens") or None,
		"images": "image" in (model.get("architecture") or {}).get("input_modalities", []),
		"tools": "tools" in parameters,
	}
	if "reasoning" in parameters:
		reasoning = model.get("reasoning") or {}
		supported = reasoning.get("supported_efforts") or []
		efforts = [effort for effort in EFFORTS if effort in supported]
		row["reasoning"] = []
		if reasoning.get("mandatory") is False:
			row["reasoning"].append({"type": "toggle"})
		if efforts:
			row["reasoning"].append({"type": "effort", "values": efforts})
	pricing = model.get("pricing") or {}
	cost = {}
	for key, source in OPENROUTER_COST_KEYS.items():
		if source in pricing:
			cost[key] = round(float(pricing[source]) * 1_000_000, 6)
	if cost:
		row["cost"] = cost
	return row


if __name__ == "__main__":
	main()
