"""The effort-to-provider-params mapping."""

import sys
from unittest.mock import patch

from flow_harness.model import litellm as litellm_model
from flow_harness.model.base import ModelRequest
from flow_harness.model.litellm import LiteLLMModel, _litellm_params
from flow_harness.model.reasoning import reasoning_params


def _catalog(monkeypatch, info):
	"""Pin what litellm claims about every model; None = unknown to litellm."""
	monkeypatch.setattr(litellm_model, "_model_info", lambda model: info)


def test_codex_effort_goes_into_the_responses_reasoning_object():
	for effort in ("low", "high", "xhigh"):
		assert reasoning_params("codex/gpt-5", effort) == {"reasoning": {"effort": effort, "summary": "auto"}}
	assert reasoning_params("codex/gpt-5", "minimal") == {"reasoning": {"effort": "low", "summary": "auto"}}
	assert reasoning_params("codex/gpt-5", "max") == {"reasoning": {"effort": "xhigh", "summary": "auto"}}
	# no off switch, so nothing is sent
	assert reasoning_params("codex/gpt-5", "off") is None


def test_every_other_model_gets_the_level_itself_for_its_class_to_word():
	models = (
		"grove/anthropic/claude-opus-5",
		"grove/openai/gpt-6-luna",
		"anthropic/claude-opus-5",
		"openai/gpt-6-luna",
		"gemini/gemini-3-pro",
		"deepseek/deepseek-v4-pro",
		"groq/openai/gpt-oss-120b",
		"cerebras/gpt-oss-120b",
		"xai/grok-4.5",
		"openrouter/moonshotai/kimi-k2.5",
		"mistral/magistral-medium-latest",
		"ollama/qwen3",
		"custom/openai/gpt-x",
		"acme/a-name-of-ones-own",
		"opencode-go/kimi-k3",
		"bedrock/converse/global.openai.gpt-6-luna",
	)
	with patch.dict(sys.modules, {"litellm": None}):  # LiteLLM is not asked about any model
		for model in models:
			for effort in ("off", "minimal", "high", "max"):
				assert reasoning_params(model, effort) == {"reasoning_effort": effort}, model
			assert reasoning_params(model, None) is None


def test_litellm_effort_is_clamped_to_what_the_model_supports(monkeypatch):
	reasons = {"supports_reasoning": True}
	no_minimal = {**reasons, "supports_minimal_reasoning_effort": False}
	no_low = {**no_minimal, "supports_low_reasoning_effort": False}
	xhigh = {**reasons, "supports_xhigh_reasoning_effort": True}
	unguarded = ["reasoning_effort"]
	cases = [
		# (litellm's model info, model, effort, params)
		(reasons, "openai/gpt-5", "minimal", {"reasoning_effort": "minimal"}),
		(reasons, "openai/gpt-5", "low", {"reasoning_effort": "low"}),
		(reasons, "openai/gpt-5", "medium", {"reasoning_effort": "medium"}),
		(reasons, "openai/gpt-5", "high", {"reasoning_effort": "high"}),
		({"supports_reasoning": None}, "openai/gpt-4o", "high", None),
		# xhigh and max are opt-in per model
		(reasons, "gemini/gemini-2.5-pro", "xhigh", {"reasoning_effort": "high"}),
		(reasons, "gemini/gemini-2.5-pro", "max", {"reasoning_effort": "high"}),
		(xhigh, "openai/gpt-5.5", "xhigh", {"reasoning_effort": "xhigh"}),
		(xhigh, "openai/gpt-5.5", "max", {"reasoning_effort": "xhigh"}),
		(
			{**reasons, "supports_max_reasoning_effort": True},
			"openai/gpt-6",
			"max",
			{"reasoning_effort": "max"},
		),
		# minimal and low clamp up only when explicitly disabled
		(no_minimal, "openai/o1", "minimal", {"reasoning_effort": "low"}),
		(no_low, "openai/gpt-5.5-pro", "minimal", {"reasoning_effort": "medium"}),
		(no_low, "openai/gpt-5.5-pro", "low", {"reasoning_effort": "medium"}),
		# unknown to litellm, or a provider listed without the param: bypass its guard
		(
			None,
			"custom-gateway/new-model",
			"max",
			{"reasoning_effort": "max", "allowed_openai_params": unguarded},
		),
		(
			{**reasons, "supported_openai_params": ["temperature"]},
			"custom-gateway/openai/gpt-x",
			"high",
			{"reasoning_effort": "high", "allowed_openai_params": unguarded},
		),
		(
			{**reasons, "supported_openai_params": ["reasoning_effort"]},
			"openai/gpt-x",
			"high",
			{"reasoning_effort": "high"},
		),
	]
	for info, model, effort, params in cases:
		_catalog(monkeypatch, info)
		assert _litellm_params(model, effort) == params, (model, effort)


def test_the_litellm_class_words_the_level_it_is_handed(monkeypatch):
	def kwargs(effort, **params):
		model = LiteLLMModel("bedrock/model-x", params=params)
		request = ModelRequest(messages=[], tools=[], params={"reasoning_effort": effort} if effort else None)
		return model._completion_kwargs(request)

	_catalog(monkeypatch, {"supports_reasoning": True})
	assert kwargs("xhigh")["reasoning_effort"] == "high"
	# no portable off switch: the model's own level stands, as LiteLLM would take it
	assert "reasoning_effort" not in kwargs("off")
	assert kwargs("off", reasoning_effort="xhigh")["reasoning_effort"] == "high"
	assert kwargs("off", reasoning_effort="none")["reasoning_effort"] == "none"
	# titles and reviews put it in the model's own params
	assert "reasoning_effort" not in kwargs(None, reasoning_effort="off")
	assert kwargs(None, reasoning_effort="high")["reasoning_effort"] == "high"
	# a value that is not one of Flow's levels goes as written
	assert kwargs(None, reasoning_effort="none")["reasoning_effort"] == "none"
	_catalog(monkeypatch, None)
	assert kwargs("max") == {
		**kwargs(None),
		"reasoning_effort": "max",
		"allowed_openai_params": ["reasoning_effort"],
	}
	_catalog(monkeypatch, {"supports_reasoning": False})
	assert "reasoning_effort" not in kwargs("high")
