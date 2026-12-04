"""OpenAI-compatible gateways over plain HTTP: `openai/<id>` at a custom `api_base`, such as
Grove's OpenAI API. The request, stream and errors are `LiteLLMModel`'s; only the transport
differs, because importing LiteLLM is most of the flow server's memory."""

from __future__ import annotations

import json
import os
import re
from collections.abc import AsyncIterator
from typing import Any

import httpx

from flow_harness.model.catalog import model_cost, model_info
from flow_harness.model.errors import ProviderError, normalize_provider_error, provider_error_from_http
from flow_harness.model.litellm import LiteLLMModel, _attr

# LiteLLM call options in the completion kwargs; the rest is the request body
LITELLM_OPTIONS = frozenset(
	{
		"api_key",
		"api_base",
		"extra_headers",
		"num_retries",
		"allowed_openai_params",
		"timeout",
		"request_timeout",
	}
)


def is_openai_compatible(name: str, api_base: str | None) -> bool:
	"""An OpenAI-API model at a gateway. OpenAI's own API keeps LiteLLM's parameter rules."""
	return name.startswith("openai/") and bool(api_base) and "api.openai.com" not in api_base


class OpenAICompatibleModel(LiteLLMModel):
	async def _complete(self, kwargs: dict[str, Any]) -> Any:
		body = {key: value for key, value in kwargs.items() if key not in LITELLM_OPTIONS}
		body.update(body.pop("extra_body", None) or {})
		body["model"] = self.name.partition("/")[2]
		if _takes_max_completion_tokens(body["model"]) and "max_tokens" in body:
			body["max_completion_tokens"] = body.pop("max_tokens")
		api_key = kwargs.get("api_key") or os.environ.get("OPENAI_API_KEY")
		headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
		headers.update(kwargs.get("extra_headers") or {})
		request = {
			"url": f"{kwargs['api_base'].rstrip('/')}/chat/completions",
			"json": body,
			"headers": headers,
		}
		if body.get("stream"):
			# opened on the first read: a stream the caller drops unread then holds no connection
			return _sse_chunks(request, _transport_timeout(kwargs), self.provider)
		async with httpx.AsyncClient(timeout=_transport_timeout(kwargs)) as client:
			response = await client.post(**request)
			await _raise_for_status(response, self.provider)
			return response.json()

	def _provider_error(self, error: Exception) -> ProviderError:
		if isinstance(error, ProviderError):
			return error
		return normalize_provider_error(error, provider=self.provider)

	def _table_cost(self, usage: Any, service_tier: str | None) -> float:
		entry = model_info(self.name)
		if not entry or usage is None:
			return 0.0
		cached = _attr(_attr(usage, "prompt_tokens_details"), "cached_tokens") or 0
		prompt = _attr(usage, "prompt_tokens") or 0
		completion = _attr(usage, "completion_tokens") or 0
		price = _tier_prices(entry, prompt, service_tier)
		cache_price = price("cache_read_input_token_cost")
		uncached = prompt - cached if cache_price is not None else prompt
		return (
			uncached * (price("input_cost_per_token") or 0.0)
			+ cached * (cache_price or 0.0)
			+ completion * (price("output_cost_per_token") or 0.0)
		)


def _takes_max_completion_tokens(model: str) -> bool:
	"""OpenAI's reasoning models, which take max_completion_tokens: LiteLLM's rule for its rename."""
	name = model.split("/")[-1]
	if ("gpt-5" in model or "gpt-6" in model) and not name.startswith("gpt-5-chat"):
		return True
	entry = model_cost().get(name)
	is_openai = isinstance(entry, dict) and entry.get("litellm_provider") == "openai"
	return len(name) > 1 and name[0] == "o" and name[1].isdigit() and is_openai


def _tier_prices(entry: dict[str, Any], prompt_tokens: int, service_tier: str | None):
	"""The price of each field for a prompt this long, in this service tier: a long prompt takes
	the `_above_<N>k_tokens` prices, and a `flex` or `priority` response the prices of its tier."""
	tiers = sorted(
		int(match.group(1))
		for key in entry
		if (match := re.fullmatch(r"input_cost_per_token_above_(\d+)k_tokens", key))
	)
	tier = next((size for size in reversed(tiers) if prompt_tokens > size * 1000), None)

	def price(field: str) -> float | None:
		sized = f"{field}_above_{tier}k_tokens" if tier is not None else field
		for key in (f"{sized}_{service_tier}", sized, f"{field}_{service_tier}", field):
			if (value := entry.get(key)) is not None:
				return value
		return None

	return price


def _transport_timeout(kwargs: dict[str, Any]) -> httpx.Timeout:
	"""The call's own timeout, as LiteLLM gives it to HTTPX; else no read limit, since the caller
	times out a silent response itself."""
	timeout = kwargs.get("timeout")
	if timeout is None:
		timeout = kwargs.get("request_timeout")
	if isinstance(timeout, httpx.Timeout):
		return timeout
	if timeout is not None:
		return httpx.Timeout(float(timeout))
	return httpx.Timeout(None, connect=30)


async def _raise_for_status(response: httpx.Response, provider: str) -> None:
	if response.is_success:
		return
	body = await response.aread()
	raise provider_error_from_http(
		status_code=response.status_code, provider=provider, body=body, headers=response.headers
	)


async def _sse_chunks(request: dict[str, Any], timeout: httpx.Timeout, provider: str) -> AsyncIterator[dict]:
	"""The `data:` events of a chat-completions stream as dicts, until `[DONE]`. An event may
	spread its data over several lines; a blank line ends it."""
	async with (
		httpx.AsyncClient(timeout=timeout) as client,
		client.stream("POST", **request) as response,
	):
		await _raise_for_status(response, provider)
		lines: list[str] = []
		async for line in _ended_lines(response):
			if line.startswith("data:"):
				lines.append(line[5:].removeprefix(" "))
				continue
			if line or not lines:
				continue
			data, lines = "\n".join(lines), []
			if data.strip() == "[DONE]":
				break
			chunk = json.loads(data)
			if isinstance(chunk, dict) and chunk.get("error"):
				raise provider_error_from_http(
					status_code=response.status_code, provider=provider, body=chunk
				)
			yield chunk


async def _ended_lines(response: httpx.Response) -> AsyncIterator[str]:
	"""The stream's lines, then a blank one, so an event that the stream does not close still ends."""
	async for line in response.aiter_lines():
		yield line
	yield ""
