"""The effort-to-provider-params mapping."""

from flow_harness.model.reasoning import reasoning_params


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
	for model in models:
		for effort in ("off", "minimal", "high", "max"):
			assert reasoning_params(model, effort) == {"reasoning_effort": effort}, model
		assert reasoning_params(model, None) is None
