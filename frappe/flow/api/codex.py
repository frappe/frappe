# Copyright (c) 2026, Frappe Technologies and contributors
# License: MIT. See LICENSE

from __future__ import annotations

import asyncio
import time
from secrets import token_urlsafe

import httpx

import frappe
from frappe import _
from frappe.flow.api.setup import _check_can_connect, _save_provider
from frappe.flow.daemon.lifecycle import site_data_dir
from frappe.utils import cint
from frappe.utils.synchronization import filelock

PROVIDER = "codex"
ATTEMPT = "flow:codex-device-login"
LIFETIME = 900


def enabled() -> bool:
	return bool(cint(frappe.conf.flow_codex_device_login))


def credential_store():
	from flow_harness.model.credentials import CredentialStore

	return CredentialStore(str(site_data_dir() / "credentials.json"))


def _check_admin() -> None:
	frappe.only_for("System Manager")
	_check_can_connect()
	if not enabled():
		frappe.throw(_("ChatGPT device-code login is disabled."), frappe.PermissionError)
	if frappe.db.exists("Flow Provider", PROVIDER):
		frappe.has_permission("Flow Provider", "write", PROVIDER, throw=True)


def _post(url, **kwargs):
	try:
		return httpx.post(url, timeout=10, **kwargs)
	except httpx.HTTPError:
		frappe.throw(_("Could not reach OpenAI. Try again."))


def _payload(response):
	try:
		response.raise_for_status()
		return response.json()
	except (ValueError, httpx.HTTPError):
		frappe.throw(_("OpenAI could not complete device-code sign-in."))


@frappe.whitelist(methods=["POST"])
def start() -> dict:
	"""Start a site connection. The browser receives only the code it must display."""
	from flow_harness.model.providers.codex import CLIENT_ID, ISSUER

	_check_admin()
	with filelock(ATTEMPT):
		data = _payload(_post(f"{ISSUER}/api/accounts/deviceauth/usercode", json={"client_id": CLIENT_ID}))
		code = data.get("user_code") or data.get("usercode")
		interval = max(1, cint(data.get("interval")))
		if not code or not data.get("device_auth_id"):
			frappe.throw(_("OpenAI did not return a device code."))
		attempt = {
			"id": token_urlsafe(24),
			"owner": frappe.session.user,
			"device_auth_id": data["device_auth_id"],
			"user_code": code,
			"interval": interval,
			"next_poll": time.time(),
			"expires": time.time() + LIFETIME,
		}
		frappe.cache.set_value(ATTEMPT, attempt, expires_in_sec=LIFETIME)
	return {"id": attempt["id"], "code": code, "url": f"{ISSUER}/codex/device", "interval": interval}


@frappe.whitelist(methods=["POST"])
def poll(attempt_id: str) -> dict:
	from flow_harness.model.providers.codex import CLIENT_ID, ISSUER, TOKEN_URL, _credential

	_check_admin()
	with filelock(ATTEMPT):
		attempt = frappe.cache.get_value(ATTEMPT)
		if not attempt or attempt["id"] != attempt_id or attempt["owner"] != frappe.session.user:
			return {"status": "expired"}
		now = time.time()
		if now >= attempt["expires"]:
			return {"status": "expired"}
		if now < attempt["next_poll"]:
			return {"status": "pending"}

		attempt["next_poll"] = now + attempt["interval"]
		frappe.cache.set_value(ATTEMPT, attempt, expires_in_sec=max(1, int(attempt["expires"] - now)))
		response = _post(
			f"{ISSUER}/api/accounts/deviceauth/token",
			json={"device_auth_id": attempt["device_auth_id"], "user_code": attempt["user_code"]},
		)
		if response.status_code in (403, 404, 429):
			return {"status": "pending"}
		authorization = _payload(response)
		tokens = _payload(
			_post(
				TOKEN_URL,
				data={
					"grant_type": "authorization_code",
					"client_id": CLIENT_ID,
					"redirect_uri": f"{ISSUER}/deviceauth/callback",
					"code": authorization["authorization_code"],
					"code_verifier": authorization["code_verifier"],
				},
			)
		)
		credential = _credential(tokens)
		if not credential.account_id or not credential.refresh:
			frappe.throw(_("OpenAI did not return the credentials required for Flow."))
		_save_provider(PROVIDER, None, None)
		credential_store().set_oauth(PROVIDER, credential)
		frappe.cache.delete_value(ATTEMPT)
		return {"status": "connected"}


def disconnect() -> None:
	with filelock(ATTEMPT):
		if not frappe.db.exists("Flow Provider", PROVIDER):
			frappe.cache.delete_value(ATTEMPT)
			credential_store().delete(PROVIDER)


def models() -> list[str]:
	from flow_harness.model.discovery import _models_for_provider

	async def discover():
		async with httpx.AsyncClient(timeout=10) as client:
			return await _models_for_provider(PROVIDER, credential_store(), client)

	return sorted({model.name for model in asyncio.run(discover())})


def check_model(model_id: str) -> None:
	from flow_harness.events import AssistantMessage, UserMessage
	from flow_harness.model import ModelRequest, get_model
	from flow_harness.model.auth import resolve_model_auth

	async def check():
		auth = await resolve_model_auth(model_id, credential_store())
		model = get_model(
			model_id,
			api_key=auth.api_key,
			api_base=auth.base_url,
			headers=auth.headers,
			refresh_auth=auth.refresh,
		)
		request = ModelRequest(messages=[UserMessage(content="Reply with OK.")], max_output_tokens=16)
		async with asyncio.timeout(20):
			async for event in model.run(request):
				if isinstance(event, AssistantMessage):
					return event.stop_reason in ("stop", "length")
		return False

	if not asyncio.run(check()):
		raise ValueError("Codex did not complete the model check")
