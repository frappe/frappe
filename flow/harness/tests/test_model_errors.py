import json
import time

import httpx

from flow_harness.model.errors import (
	normalize_provider_error,
	provider_error_from_http,
)


def test_http_error_classification():
	overflow = {
		"error": {
			"code": "context_length_exceeded",
			"message": "Your input exceeds the context window of this model.",
		}
	}
	cases = [
		(429, {"error": {"message": "slow down"}}, "rate_limit", True),
		(503, {"error": {"message": "overloaded"}}, "overloaded", True),
		(400, {"error": {"message": "bad parameter"}}, "invalid_request", False),
		(400, overflow, "context_overflow", False),
		(401, {"error": {"message": "invalid API key"}}, "auth", False),
		(401, {"error": {"message": "access token expired"}}, "auth", True),
		# transient by LLM-API convention rather than HTTP semantics
		(409, "", "overloaded", True),
		(425, "", "overloaded", True),
	]
	for status, body, kind, retryable in cases:
		error = provider_error_from_http(status_code=status, provider="test", body=body)
		assert (error.kind, error.retryable, error.status_code) == (kind, retryable, status), body
	error = provider_error_from_http(status_code=400, provider="openai", body=overflow)
	assert "context_length_exceeded" in error.detail

	# a full context is worded many ways, and each must lead to a compaction
	for message in (
		"This model's maximum context length is 8192 tokens.",
		"prompt is too long: 250000 tokens > 200000 maximum",
		"Input tokens exceed the configured limit of 272000 tokens.",
		"The input (9000 tokens) is longer than the model's context length (8192 tokens).",
		"Requested tokens exceed context limit",
		"Input is over the model's maximum context limit",
		"the request exceeds the available context size",
		"The input token count exceeds the maximum number of tokens allowed",
	):
		error = provider_error_from_http(
			status_code=400, provider="test", body={"error": {"message": message}}
		)
		assert error.kind == "context_overflow", message

	# quota and subscription usage limits are not transient rate limits
	for body in (
		{"error": {"code": "insufficient_quota", "message": "billing quota exceeded"}},
		{"detail": "You've hit your usage limit. Try again after your quota resets."},
		{"error": {"type": "GoUsageLimitError", "message": "Monthly usage limit reached"}},
		{"error": {"message": "Enable available balance usage to continue."}},
	):
		error = provider_error_from_http(status_code=429, provider="opencode-go", body=body)
		assert (error.kind, error.retryable) == ("rate_limit", False), body

	seconds = provider_error_from_http(
		status_code=429, provider="test", headers=httpx.Headers({"Retry-After": "2.5"})
	)
	milliseconds = provider_error_from_http(
		status_code=503, provider="test", headers=httpx.Headers({"retry-after-ms": "750"})
	)
	assert (seconds.retry_after_seconds, milliseconds.retry_after_seconds) == (2.5, 0.75)


def test_raised_failures_are_typed():
	request = httpx.Request("POST", "https://provider.test")
	cases = [
		(TimeoutError(), "timeout"),
		(httpx.ReadTimeout("slow", request=request), "timeout"),
		(httpx.ConnectError("refused", request=request), "transport"),
		(httpx.RemoteProtocolError("disconnected", request=request), "transport"),
		(httpx.DecodingError("bad gzip", request=request), "transport"),
		# Codex reports transient failures as snake_case codes on a 200 SSE frame, so
		# there is no status to fall back on and the marker must match either spelling
		*[
			(RuntimeError(f"error: {code}: upstream"), "overloaded")
			for code in ("service_unavailable", "temporarily_unavailable", "internal_error", "server_error")
		],
		(RuntimeError("503 Service Unavailable"), "overloaded"),
	]
	for raised, kind in cases:
		error = normalize_provider_error(raised, provider="codex")
		assert (error.kind, error.retryable) == (kind, True), raised


def test_openrouter_rate_limit_waits_until_its_reset(monkeypatch):
	"""OpenRouter gives its reset time only in the error body, in epoch milliseconds."""
	body = {
		"error": {
			"message": "Rate limit exceeded: new-account-rpm/openai/gpt-6-luna-pro-20260922.",
			"code": 429,
			"metadata": {
				"headers": {
					"X-RateLimit-Limit": "20",
					"X-RateLimit-Remaining": "0",
					"X-RateLimit-Reset": "1790586900000",
				}
			},
		}
	}
	cases = [
		(4.5, 5.5),  # a second more, should our clock run ahead
		(59.5, 60.0),  # but no more than the retry waits
		(3600.0, 3600.0),  # too long to retry anyway
	]
	for to_reset, wait in cases:
		monkeypatch.setattr(time, "time", lambda: 1790586900 - to_reset)

		for raw in (json.dumps(body).encode(), json.dumps(body), body):
			error = provider_error_from_http(status_code=429, provider="openrouter", body=raw)
			assert (error.kind, error.retryable, error.retry_after_seconds) == ("rate_limit", True, wait)

	# a header's wait stands over the body's
	error = provider_error_from_http(
		status_code=429, provider="openrouter", body=body, headers={"retry-after": "2"}
	)
	assert error.retry_after_seconds == 2
	# and only a rate limit waits for it
	down = {"error": {"message": "upstream is down", "metadata": body["error"]["metadata"]}}
	error = provider_error_from_http(status_code=503, provider="openrouter", body=down)
	assert error.retry_after_seconds is None

	# the provider's own error may come whole, not as text
	for raw in ({"error": "prompt is too long"}, ["prompt is too long"]):
		long = {"error": {"message": "Provider returned error", "metadata": {"raw": raw}}}
		error = provider_error_from_http(status_code=400, provider="openrouter", body=long)
		assert error.kind == "context_overflow"
	blank = {"error": {"message": "Provider returned error", "metadata": {"raw": " "}}}
	assert provider_error_from_http(status_code=400, provider="openrouter", body=blank).detail == (
		"Provider returned error"
	)


def test_a_run_error_says_what_the_provider_said_under_its_name():
	from flow_harness.model.errors import ProviderError
	from flow_harness.session.session import _run_error

	def failure(provider, status_code=402):
		return ProviderError(
			kind="unknown",
			retryable=False,
			status_code=status_code,
			provider=provider,
			detail="credit balance exhausted",
		)

	assert _run_error(failure("grove")).message == "grove (402): credit balance exhausted"
	assert _run_error(failure("openai")).message == "OpenAI API (402): credit balance exhausted"
	assert _run_error(failure("openai", None)).message == "OpenAI API: credit balance exhausted"
	assert _run_error(failure("grove")).status_code == 402
	assert _run_error(RuntimeError("boom")).message == "RuntimeError: boom"


def test_a_refused_field_listed_as_faults_is_shown_without_its_value():
	fault = {
		"type": "extra_forbidden",
		"loc": ["body", "stream_options"],
		"msg": "Extra inputs are not permitted",
		"input": "sk-secret",
	}
	for body in (
		{"detail": [fault]},
		{"object": "error", "message": {"detail": [fault]}, "type": "invalid_request_error"},
	):
		error = provider_error_from_http(status_code=422, provider="mistral", body=json.dumps(body).encode())
		assert "body.stream_options: Extra inputs are not permitted" in error.detail
		assert "sk-secret" not in error.detail
		assert (error.kind, error.retryable) == ("invalid_request", False)
	# an empty one adds nothing
	assert (
		provider_error_from_http(status_code=422, provider="mistral", body={"detail": []}).detail
		== "HTTP 422"
	)


def test_an_in_stream_code_that_is_no_http_status_is_not_read_as_one():
	from flow_harness.model.provider_apis.provider_api import _stream_error

	balance = {"error": {"code": 1113, "message": "Insufficient balance"}}
	error = _stream_error(balance, "acme")
	assert error.status_code is None and "Insufficient balance" in error.detail
	assert _stream_error({"error": {"code": 429, "message": "slow down"}}, "acme").kind == "rate_limit"
