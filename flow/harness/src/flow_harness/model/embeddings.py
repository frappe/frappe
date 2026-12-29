"""Embeddings: OpenAI's `/embeddings` for most APIs; Gemini's own `batchEmbedContents` for
Gemini."""

from __future__ import annotations

import time
from typing import Any

import httpx

from flow_harness.model.errors import ProviderError, normalize_provider_error, provider_error_from_http
from flow_harness.model.provider_apis.provider_api import _ssl_context
from flow_harness.model.providers import azure
from flow_harness.model.providers.builtin import APIS, provider_address
from flow_harness.model.providers.grove import PREFIX as GROVE
from flow_harness.model.retry import _MAX_TRANSIENT_RETRIES, _retry_delay_seconds

# the longest wait before another try: embeddings are asked inside web requests too
MAX_RETRY_WAIT_SECONDS = 10.0


def embed(
	name: str,
	texts: list[str],
	*,
	api: str | None = None,
	api_key: str | None = None,
	api_base: str | None = None,
	params: dict[str, Any] | None = None,
	timeout: float = 120,
	retries: int = _MAX_TRANSIENT_RETRIES,
) -> list[list[float]]:
	"""One vector per text, in order. `params` go into the body, but `headers`, `timeout` and
	Azure's `deployment`.
	`retries` is how often a passing fault is tried again."""
	provider, _, unprefixed_model_id = name.partition("/")
	if provider == GROVE:
		if not api_base:
			raise ValueError("Grove models need the gateway's URL as api_base")
		api, base = "chat_completions", f"{api_base.rstrip('/')}/openai/v1"
	elif provider == azure.PREFIX:
		if not api_base:
			raise ValueError("Azure models need the resource's URL as api_base")
		api, base = "chat_completions", azure.openai_base(api_base)
	else:
		api, base = provider_address(name, api, api_base)
	if api == "anthropic_messages":
		raise ValueError("Anthropic's API has no embeddings")
	params = dict(params or {})
	headers = dict(params.pop("headers", None) or {})
	timeout = float(params.pop("timeout", None) or timeout)
	if provider == azure.PREFIX:
		unprefixed_model_id = params.pop("deployment", None) or unprefixed_model_id
	api_key = api_key.strip() if api_key else None
	base = base.rstrip("/")
	if api == "gemini":
		unprefixed_model_id = unprefixed_model_id.removeprefix("models/")
		url = f"{base}/models/{unprefixed_model_id}:batchEmbedContents"
		if api_key:
			headers["x-goog-api-key"] = api_key
		requests = [
			{"model": f"models/{unprefixed_model_id}", "content": {"parts": [{"text": text}]}, **params}
			for text in texts
		]
		body: dict[str, Any] = {"requests": requests}
	else:
		# a base given as the chat's whole address works here too, as it does for chats
		url = f"{base.removesuffix(APIS[api].path).removesuffix('/embeddings')}/embeddings"
		if api_key and provider == azure.PREFIX:
			headers[azure.KEY_HEADER] = api_key
		elif api_key:
			headers["Authorization"] = f"Bearer {api_key}"
		body = {"model": unprefixed_model_id, "input": texts, **params}
	data = _post(url, body, headers, timeout, provider, retries)
	try:
		if api == "gemini":
			return [[float(value) for value in row["values"]] for row in data["embeddings"]]
		rows = sorted(data["data"], key=lambda row: row.get("index") or 0)
		return [[float(value) for value in row["embedding"]] for row in rows]
	except (KeyError, TypeError, ValueError, AttributeError):
		raise ProviderError(
			kind="unknown",
			retryable=False,
			status_code=None,
			provider=provider,
			detail="The answer has no embeddings",
		) from None


def _post(
	url: str, body: dict[str, Any], headers: dict[str, str], timeout: float, provider: str, retries: int
) -> Any:
	"""A rate limit, an overload or a dropped connection is tried again, as a chat's is."""
	for retry_index in range(retries + 1):
		try:
			return _post_once(url, body, headers, timeout, provider)
		except ProviderError as error:
			delay = _retry_delay_seconds(error, retry_index)
			last = retry_index == retries
			if not error.retryable or error.kind == "auth" or last or delay > MAX_RETRY_WAIT_SECONDS:
				raise
			time.sleep(delay)


def _post_once(url: str, body: dict[str, Any], headers: dict[str, str], timeout: float, provider: str) -> Any:
	try:
		with httpx.Client(verify=_ssl_context(), timeout=timeout, follow_redirects=True) as client:
			response = client.post(url, json=body, headers=headers)
	except (httpx.LocalProtocolError, UnicodeEncodeError):
		# httpx's message quotes the header, which may be the key
		raise ProviderError(
			kind="invalid_request",
			retryable=False,
			status_code=None,
			provider=provider,
			detail="The request could not be sent: the API key or a header has a character that is not allowed",
		) from None
	except httpx.HTTPError as exc:
		raise normalize_provider_error(exc, provider=provider) from exc
	if not response.is_success:
		raise provider_error_from_http(
			status_code=response.status_code,
			provider=provider,
			body=response.content,
			headers=response.headers,
		)
	try:
		return response.json()
	except ValueError:
		raise ProviderError(
			kind="unknown",
			retryable=False,
			status_code=response.status_code,
			provider=provider,
			detail="The answer is not JSON",
		) from None
