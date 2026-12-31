"""Sign in to a provider through Frappe Cloud.

Central holds each provider's app and its secret. This site reaches Central through its own Pilot,
and keeps only the PKCE verifier and, after the sign-in, its own tokens. An app uses `OAuthRelay`
for the sign-in, refresh, revoke and disconnect of its provider, and `verify_webhook` for the events
that Central sends on.
"""

import base64
import hashlib
import hmac
import re
import secrets
import time
from collections.abc import Mapping

from oauthlib.oauth2 import WebApplicationClient

import frappe
from frappe.integrations.frappe_providers.cloud_settings import PilotClient, is_v2_site
from frappe.utils.data import get_host_name_from_request

RELAY_API = "central.api.oauth"
# Mailboxes keep the older name: a Central without frappe/central#762 has only this one.
EMAIL_API = "central.api.email_oauth"
EMAIL_PROVIDERS = frozenset({"microsoft", "google", "yahoo", "yandex"})
# The Token URI of a Connected App that refreshes through Central is this + the provider key.
FRAPPE_CLOUD_RELAY = "frappe-cloud-relay:"
NOTE_TTL = 10 * 60
PROVIDERS_KEY = "oauth_relay_providers:"
PROVIDERS_TTL = 10 * 60
# Central's API and method names go into the Pilot URL path.
DOTTED_NAME = re.compile(r"[a-z_][a-z0-9_]*(\.[a-z_][a-z0-9_]*)*")
WEBHOOK_SECRET_PREFIX = "whsec_"
# Central signs again on each try, so an older timestamp is a copy of an old request.
WEBHOOK_TOLERANCE = 5 * 60
WEBHOOK_TIMESTAMP_DIGITS = 12


class OAuthRelay:
	"""The sign-in of one provider through Frappe Cloud."""

	def __init__(self, provider: str, api: str | None = None):
		self.provider = provider
		self.api = api or (EMAIL_API if provider in EMAIL_PROVIDERS else RELAY_API)

	@classmethod
	def for_token_uri(cls, token_uri: str | None) -> "OAuthRelay | None":
		"""The relay of a Connected App, or None when the app has its own token endpoint."""
		if (token_uri or "").startswith(FRAPPE_CLOUD_RELAY):
			return cls(token_uri.removeprefix(FRAPPE_CLOUD_RELAY))

	def is_available(self) -> bool:
		"""False on a self-hosted site, on the first Frappe Cloud, and when Central has the provider
		turned off or does not answer. The app can then show its own key form."""
		if not is_v2_site():
			return False
		try:
			return self.provider in get_active_providers(self.api)
		except frappe.ValidationError:
			frappe.clear_last_message()
			frappe.log_error(f"Couldn't get the sign-in providers from Frappe Cloud ({self.api})")
			return False

	def start(
		self,
		callback_path: str,
		context: dict | None = None,
		login_hint: str | None = None,
		pkce: bool = True,
	) -> str:
		"""Return the provider's sign-in link. The provider sends the browser back to `callback_path`
		with a state; `take_note(state)` then gives back `context`. Intuit, for one, has no PKCE."""
		if not callback_path.startswith("/") or callback_path.startswith("//"):
			raise ValueError(f"The callback path must be a path on this site: {callback_path!r}")
		client = WebApplicationClient(None)
		verifier = client.create_code_verifier(64) if pkce else None
		state = secrets.token_urlsafe(16)
		link = self.call(
			"start",
			state=state,
			code_challenge=client.create_code_challenge(verifier, "S256") if pkce else "",
			return_url=get_host_name_from_request() + callback_path,
			**({"login_hint": login_hint} if login_hint else {}),
		)
		note = {
			**(context or {}),
			"user": frappe.session.user,
			"verifier": verifier,
			"provider": self.provider,
			"client_id": link.get("client_id"),
			"authorization_uri": link["authorize_url"].split("?")[0],
			"scopes": link.get("scopes") or [],
		}
		frappe.cache.set_value(note_key(state), note, expires_in_sec=NOTE_TTL)
		return link["authorize_url"]

	def exchange_code(self, note: dict, code: str) -> dict:
		"""The tokens for the code that the provider sent back. For a provider with webhooks, Central
		also sends `account_id` and `webhook_secret`."""
		verifier = {"code_verifier": note["verifier"]} if note.get("verifier") else {}
		return self.call("relay_token", grant_type="authorization_code", code=code, **verifier)

	def refresh(self, refresh_token: str, scope: str | None = None, **account) -> dict:
		"""New tokens. A provider with webhooks sends `account_id` and `webhook_secret`, so Central
		refreshes only for the site that signed in."""
		data = {**account, "grant_type": "refresh_token", "refresh_token": refresh_token}
		return self.call("relay_token", **data, **({"scope": scope} if scope else {}))

	def revoke(self, token: str) -> None:
		self.call("relay_revoke", token=token)

	def disconnect(self, account_id: str) -> None:
		"""Central stops sending this site the events of the account, and another site can connect it."""
		self.call("disconnect", account_id=account_id)

	def call(self, method: str, **data) -> dict:
		"""Call Central's `<api>.<method>` through this site's Pilot."""
		return call_central(self.api, method, provider=self.provider, **data)


def get_active_providers(api: str = RELAY_API) -> dict[str, str | None]:
	"""The providers Frappe Cloud has turned on, each with its client ID when Central sends one.
	Central is asked at most every 10 minutes."""
	key = PROVIDERS_KEY + api
	active = frappe.cache.get_value(key)
	if active is None:
		active = call_central(api, "get_active_providers")
		active = dict.fromkeys(active) if isinstance(active, list) else active
		frappe.cache.set_value(key, active, expires_in_sec=PROVIDERS_TTL)
	return active


def clear_active_providers() -> None:
	frappe.cache.delete_keys(PROVIDERS_KEY)


def call_central(api: str, method: str, **data) -> dict | list:
	for name in (api, method):
		if not DOTTED_NAME.fullmatch(name or ""):
			raise ValueError(f"Not a Central API name: {name!r}")
	client = PilotClient()
	return client.post(client.site_path(f"central/{api}.{method}"), data)


def take_note(state: str | None) -> dict | None:
	"""The note of a sign-in that this user started, once. None when it expired or is another user's."""
	if not state:
		return None
	note = frappe.cache.get_value(note_key(state), expires=True, use_local_cache=False)
	if not note or note["user"] != frappe.session.user:
		return None
	# Only the one callback whose delete removes the key gets the note.
	key = frappe.cache.make_key(note_key(state))
	frappe.local.cache.pop(key, None)
	return note if frappe.cache.delete(key) else None


def note_key(state: str) -> str:
	return f"pkce_verifier:{state}"


def relay_refresh(app, token_cache) -> dict:
	"""Refresh for a Connected App whose Token URI starts with FRAPPE_CLOUD_RELAY; Central adds the secret."""
	return OAuthRelay.for_token_uri(app.token_uri).refresh(
		token_cache.get_password("refresh_token"), scope=" ".join(app.get_scopes())
	)


def verify_webhook(body: bytes, headers: Mapping[str, str], secret: str) -> bool:
	"""Check an event that Central sent on. Central signs `<id>.<timestamp>.<body>` with the decoded
	bytes of the account's `whsec_` secret, as Standard Webhooks does."""
	if not secret:
		return False
	try:
		key = base64.b64decode(secret.removeprefix(WEBHOOK_SECRET_PREFIX), validate=True)
	except ValueError:
		return False
	message_id = headers.get("webhook-id") or ""
	timestamp = headers.get("webhook-timestamp") or ""
	if not (key and message_id and timestamp.isascii() and timestamp.isdigit()):
		return False
	if len(timestamp) > WEBHOOK_TIMESTAMP_DIGITS:
		return False
	if abs(time.time() - int(timestamp)) > WEBHOOK_TOLERANCE:
		return False
	digest = hmac.new(key, f"{message_id}.{timestamp}.".encode() + body, hashlib.sha256).digest()
	expected = f"v1,{base64.b64encode(digest).decode()}".encode()
	signatures = (headers.get("webhook-signature") or "").split(" ")
	return any(hmac.compare_digest(expected, signature.encode()) for signature in signatures)
