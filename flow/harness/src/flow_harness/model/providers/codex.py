"""Codex (ChatGPT subscription): the OAuth sign-in, and OpenAI's Responses API under
Codex's own address, with the fields and limits of that serving surface."""

from __future__ import annotations

import asyncio
import os
import time
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode

import httpx

from flow_harness.model.auth import (
	AuthError,
	AuthProvider,
	RefreshAuth,
	RuntimeAuth,
	account_id_from_tokens,
	decode_jwt_claims,
	post_token,
)
from flow_harness.model.base import ModelRequest
from flow_harness.model.cancellation import ModelCancelled, await_with_cancellation
from flow_harness.model.credentials import OAuthCredential
from flow_harness.model.provider_apis.responses import ResponsesModel, _responses_input, _responses_tool

CLIENT_ID = "app_EMoamEEZ73f0CkXaXp7hrann"
ISSUER = "https://auth.openai.com"
AUTHORIZE_URL = f"{ISSUER}/oauth/authorize"
TOKEN_URL = f"{ISSUER}/oauth/token"
REDIRECT_URI = "http://localhost:1455/auth/callback"
SCOPE = "openid profile email offline_access"
ORIGINATOR = "flow"
API_BASE = "https://chatgpt.com/backend-api"
DEFAULT_EXPIRES_S = 3600
# The Codex catalog hides models newer than the version we report, so claim a far-future one.
DEFAULT_CODEX_CLIENT_VERSION = "999.0.0"
MODEL_CATALOG_TIMEOUT_SECONDS = 5.0
DEFAULT_CODEX_MAX_OUTPUT_TOKENS = 128_000
DEFAULT_AUTO_COMPACT_PERCENT = 90

# The authenticated catalog overrides these conservative subscription fallbacks.
# They deliberately describe the ChatGPT Codex serving surface, not the public API.
_CODEX_FALLBACK_CONTEXT_WINDOWS = {
	"gpt-6-astra": 272_000,
	"gpt-6-sol": 272_000,
	"gpt-6-luna": 272_000,
	"gpt-5.6-sol": 272_000,
	"gpt-5.6-terra": 272_000,
	"gpt-5.6-luna": 272_000,
	"gpt-5.6": 272_000,
	"gpt-5.5": 272_000,
	"gpt-5.4-mini": 272_000,
	"gpt-5.4-pro": 272_000,
	"gpt-5.4": 272_000,
	"gpt-5.3-codex-spark": 128_000,
	"gpt-5.3-codex": 400_000,
	"gpt-5.2": 400_000,
}


@dataclass(frozen=True)
class _CodexModelLimits:
	context_window: int | None = None
	max_output_tokens: int | None = None
	auto_compact_threshold_tokens: int | None = None


def codex_supports_images(model: str) -> bool:
	"""Whether a Codex subscription model accepts Responses ``input_image`` items."""
	return "spark" not in model.lower()


# --- OAuth provider --------------------------------------------------------


class CodexAuthProvider(AuthProvider):
	name = "codex"

	def authorize_url(self, *, challenge: str, state: str) -> str:
		params = {
			"response_type": "code",
			"client_id": CLIENT_ID,
			"redirect_uri": REDIRECT_URI,
			"scope": SCOPE,
			"code_challenge": challenge,
			"code_challenge_method": "S256",
			"state": state,
			"id_token_add_organizations": "true",
			"codex_cli_simplified_flow": "true",
			"originator": ORIGINATOR,
		}
		return f"{AUTHORIZE_URL}?{urlencode(params)}"

	async def exchange(
		self,
		code: str,
		verifier: str,
		*,
		client: httpx.AsyncClient | None = None,
		now_ms: int | None = None,
	) -> OAuthCredential:
		tokens = await post_token(
			TOKEN_URL,
			{
				"grant_type": "authorization_code",
				"client_id": CLIENT_ID,
				"code": code,
				"code_verifier": verifier,
				"redirect_uri": REDIRECT_URI,
			},
			client,
		)
		return _credential(tokens, now_ms=now_ms)

	async def refresh(
		self,
		credential: OAuthCredential,
		*,
		client: httpx.AsyncClient | None = None,
		now_ms: int | None = None,
	) -> OAuthCredential:
		tokens = await post_token(
			TOKEN_URL,
			{
				"grant_type": "refresh_token",
				"client_id": CLIENT_ID,
				"refresh_token": credential.refresh,
			},
			client,
		)
		return _credential(tokens, old_refresh=credential.refresh, now_ms=now_ms)

	def runtime_auth(self, credential: OAuthCredential) -> RuntimeAuth:
		if not credential.account_id:
			raise AuthError("Codex OAuth credential is missing its ChatGPT account id")
		return RuntimeAuth(
			token=credential.access,
			account_id=credential.account_id,
			base_url=API_BASE,
			headers={
				"chatgpt-account-id": credential.account_id,
				"originator": ORIGINATOR,
			},
		)


def _credential(
	tokens: dict, *, old_refresh: str | None = None, now_ms: int | None = None
) -> OAuthCredential:
	now = now_ms if now_ms is not None else int(time.time() * 1000)
	access = tokens["access_token"]
	return OAuthCredential(
		access=access,
		refresh=tokens.get("refresh_token") or old_refresh or "",
		expires=_expires_ms(tokens, access, now),
		account_id=account_id_from_tokens(tokens.get("id_token"), access),
	)


def _expires_ms(tokens: dict, access_token: str, now_ms: int) -> int:
	if tokens.get("expires_in"):
		return now_ms + int(tokens["expires_in"]) * 1000
	exp = decode_jwt_claims(access_token).get("exp")
	if exp:
		return int(exp) * 1000
	return now_ms + DEFAULT_EXPIRES_S * 1000


# --- the model -------------------------------------------------------------


class CodexModel(ResponsesModel):
	"""ChatGPT subscription model over the Codex Responses SSE endpoint."""

	api = "openai-codex-responses"
	path = "/codex/responses"

	def __init__(
		self,
		name: str,
		*,
		api_key: str | None = None,
		api_base: str | None = None,
		headers: dict[str, str] | None = None,
		params: dict[str, Any] | None = None,
		client: httpx.AsyncClient | None = None,
		refresh_auth: RefreshAuth | None = None,
	):
		if not api_key:
			raise ValueError("Codex requires OAuth; run `flow login codex`.")
		self._api_base = api_base or API_BASE
		super().__init__(
			name,
			provider="codex",
			unprefixed_model_id=name.split("/", 1)[1] if "/" in name else name,
			api_base=self._api_base,
			api_key=api_key,
			headers=headers,
			params=params,
			client=client,
		)
		self._refresh_auth = refresh_auth
		self._limits = _fallback_model_limits(self._unprefixed_model_id)
		self._model_limits_loaded = False

	@property
	def supports_images(self) -> bool:
		return codex_supports_images(self._unprefixed_model_id)

	@property
	def context_window(self) -> int | None:
		return self._limits.context_window

	@property
	def max_output_tokens(self) -> int | None:
		return self._limits.max_output_tokens

	@property
	def auto_compact_threshold_tokens(self) -> int | None:
		return self._limits.auto_compact_threshold_tokens

	async def load_model_limits(self, cancellation: asyncio.Event | None = None) -> None:
		"""Load this account's limits from the authenticated Codex catalog once."""
		if self._model_limits_loaded:
			return
		owns_client = self._client is None
		client = self._client or httpx.AsyncClient()
		try:
			response = await await_with_cancellation(
				client.get(
					f"{self._api_base.rstrip('/')}/codex/models",
					params={"client_version": codex_client_version()},
					headers=self._model_catalog_headers(),
					timeout=MODEL_CATALOG_TIMEOUT_SECONDS,
				),
				cancellation,
			)
			response.raise_for_status()
			discovered_limits = _catalog_model_limits(response.json(), self._unprefixed_model_id)
			if discovered_limits is not None:
				self._limits = _merge_model_limits(discovered_limits, self._limits)
		except ModelCancelled:
			raise
		except Exception:
			pass  # static limits remain the safe fallback
		finally:
			if owns_client:
				await client.aclose()
		self._model_limits_loaded = True

	def _credential_refresh(self) -> Callable[[], Awaitable[None]] | None:
		return self._refresh_credentials if self._refresh_auth is not None else None

	async def _refresh_credentials(self) -> None:
		"""`run_with_retries` refresh hook: swap in fresh runtime auth after a rejection."""
		assert self._refresh_auth is not None
		auth = await self._refresh_auth(self._api_key)
		self._api_key = auth.token
		self._api_base = auth.base_url or self._api_base
		self._url = f"{self._api_base.rstrip('/')}{self.path}"
		self._headers = {**self._headers, **auth.headers}

	def _payload(self, request: ModelRequest, params: dict[str, Any]) -> dict[str, Any]:
		payload: dict[str, Any] = {
			"model": self._unprefixed_model_id,
			"store": False,
			"stream": True,
			"instructions": request.system_prompt,
			"input": _responses_input(
				request.messages,
				self,
				resolve_attachment=request.resolve_attachment,
			),
			"text": {"verbosity": "low"},
			"include": ["reasoning.encrypted_content"],
			# codex reasons even without an effort setting; without this the summary
			# text never streams and thinking blocks come back empty
			"reasoning": {"summary": "auto"},
			"tool_choice": "auto",
			"parallel_tool_calls": True,
			**params,
		}
		if request.tools:
			payload["tools"] = [{**_responses_tool(tool), "strict": None} for tool in request.tools]
		return payload

	def _request_headers(self) -> dict[str, str]:
		return {
			**self._headers,
			"Authorization": f"Bearer {self._api_key}",
			"OpenAI-Beta": "responses=experimental",
			"accept": "text/event-stream",
			"content-type": "application/json",
		}

	def _model_catalog_headers(self) -> dict[str, str]:
		headers = self._request_headers()
		headers["accept"] = "application/json"
		headers.pop("content-type", None)
		return headers


def codex_client_version() -> str:
	"""Version the Codex catalog filters models by: the env override, else the far-future default."""
	return os.environ.get("FLOW_CODEX_CLIENT_VERSION") or DEFAULT_CODEX_CLIENT_VERSION


def static_context_window(model: str) -> int | None:
	"""Best-known context window without network or auth (the fallback table)."""
	return _fallback_model_limits(model).context_window


def _fallback_model_limits(model: str) -> _CodexModelLimits:
	for unprefixed_model_id, context_window_tokens in _CODEX_FALLBACK_CONTEXT_WINDOWS.items():
		if model == unprefixed_model_id or model.startswith(f"{unprefixed_model_id}-20"):
			return _CodexModelLimits(
				context_window=context_window_tokens,
				max_output_tokens=DEFAULT_CODEX_MAX_OUTPUT_TOKENS,
				auto_compact_threshold_tokens=(context_window_tokens * DEFAULT_AUTO_COMPACT_PERCENT // 100),
			)
	return _CodexModelLimits()


def _catalog_model_limits(payload: object, model: str) -> _CodexModelLimits | None:
	if not isinstance(payload, Mapping):
		return None
	models = payload.get("models")
	if not isinstance(models, list):
		return None
	for item in models:
		if not isinstance(item, Mapping) or item.get("slug") != model:
			continue
		context_window_tokens = _positive_int(item.get("context_window")) or _positive_int(
			item.get("max_context_window")
		)
		if context_window_tokens is None:
			return None
		effective_percent = _positive_int(item.get("effective_context_window_percent")) or 100
		if effective_percent > 100:
			return None
		effective_context_window_tokens = max(1, context_window_tokens * effective_percent // 100)
		auto_compact_threshold_tokens = _positive_int(item.get("auto_compact_token_limit"))
		if auto_compact_threshold_tokens is None:
			auto_compact_threshold_tokens = context_window_tokens * DEFAULT_AUTO_COMPACT_PERCENT // 100
		return _CodexModelLimits(
			context_window=context_window_tokens,
			max_output_tokens=_positive_int(item.get("max_output_tokens")),
			auto_compact_threshold_tokens=min(auto_compact_threshold_tokens, effective_context_window_tokens),
		)
	return None


def _merge_model_limits(discovered: _CodexModelLimits, fallback: _CodexModelLimits) -> _CodexModelLimits:
	return _CodexModelLimits(
		context_window=discovered.context_window or fallback.context_window,
		max_output_tokens=discovered.max_output_tokens or fallback.max_output_tokens,
		auto_compact_threshold_tokens=(
			discovered.auto_compact_threshold_tokens or fallback.auto_compact_threshold_tokens
		),
	)


def _positive_int(value: object) -> int | None:
	if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
		return None
	return value
