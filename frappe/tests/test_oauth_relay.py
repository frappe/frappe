import base64
import hashlib
import hmac
import time
from unittest.mock import MagicMock, patch

import frappe
from frappe.integrations.frappe_providers import oauth_relay
from frappe.integrations.frappe_providers.oauth_relay import OAuthRelay
from frappe.tests import IntegrationTestCase
from frappe.utils import set_request

V2 = {"pilot_endpoint": "http://pilot.test", "pilot_auth_token": "pt"}
LINK = {"authorize_url": "https://appcenter.example.com/connect?x=1", "client_id": "cid", "scopes": ["a"]}
CALLBACK = "/api/method/my_app.api.callback"


def pilot_path(api: str, method: str) -> str:
	return f"sites/{frappe.local.site}/central/{api}.{method}"


class TestOAuthRelay(IntegrationTestCase):
	def setUp(self) -> None:
		self.enterContext(patch.dict(frappe.conf, V2))
		self.pilot: MagicMock = self.enterContext(
			patch.object(oauth_relay.PilotClient, "post", return_value=LINK)
		)
		oauth_relay.clear_active_providers()
		self.addCleanup(oauth_relay.clear_active_providers)
		set_request(method="POST", base_url="http://site.localhost:8000")

	def test_mail_providers_keep_the_email_api(self) -> None:
		self.assertEqual(OAuthRelay("google").api, oauth_relay.EMAIL_API)
		self.assertEqual(OAuthRelay("quickbooks").api, oauth_relay.RELAY_API)
		self.assertEqual(OAuthRelay("google", api="x.y").api, "x.y")

	def test_for_token_uri(self) -> None:
		self.assertEqual(OAuthRelay.for_token_uri("frappe-cloud-relay:quickbooks").provider, "quickbooks")
		self.assertIsNone(OAuthRelay.for_token_uri("https://login.example.com/token"))
		self.assertIsNone(OAuthRelay.for_token_uri(None))

	def test_start_keeps_the_context_for_the_callback(self) -> None:
		link = OAuthRelay("quickbooks").start(CALLBACK, {"connection": "QBO-1"}, pkce=False)

		self.assertEqual(link, LINK["authorize_url"])
		path, data = self.pilot.call_args.args
		self.assertEqual(path, pilot_path(oauth_relay.RELAY_API, "start"))
		self.assertEqual(data["provider"], "quickbooks")
		self.assertEqual(data["code_challenge"], "")
		self.assertEqual(data["return_url"], "http://site.localhost:8000" + CALLBACK)
		note = oauth_relay.take_note(data["state"])
		self.assertEqual(note["connection"], "QBO-1")
		self.assertEqual(note["authorization_uri"], "https://appcenter.example.com/connect")
		self.assertIsNone(note["verifier"])
		self.assertIsNone(oauth_relay.take_note(data["state"]), "a note is used once")

	def test_start_with_pkce_sends_a_challenge(self) -> None:
		OAuthRelay("quickbooks").start(CALLBACK, login_hint="a@example.com")

		data = self.pilot.call_args.args[1]
		note = oauth_relay.take_note(data["state"])
		challenge = base64.urlsafe_b64encode(hashlib.sha256(note["verifier"].encode()).digest())
		self.assertEqual(data["code_challenge"], challenge.decode().rstrip("="))
		self.assertEqual(data["login_hint"], "a@example.com")

	def test_another_user_cannot_take_the_note(self) -> None:
		OAuthRelay("quickbooks").start(CALLBACK)
		state = self.pilot.call_args.args[1]["state"]
		with self.set_user("Guest"):
			self.assertIsNone(oauth_relay.take_note(state))
		self.assertIsNotNone(oauth_relay.take_note(state))

	def test_a_note_goes_to_one_of_two_callbacks_at_the_same_time(self) -> None:
		OAuthRelay("quickbooks").start(CALLBACK)
		state = self.pilot.call_args.args[1]["state"]
		get_value = frappe.cache.get_value

		def other_callback_takes_it_after_this_read(*args, **kwargs):
			note = get_value(*args, **kwargs)
			frappe.cache.delete(frappe.cache.make_key(oauth_relay.note_key(state)))
			return note

		with patch.object(frappe.cache, "get_value", other_callback_takes_it_after_this_read):
			self.assertIsNone(oauth_relay.take_note(state))

	def test_start_refuses_a_callback_that_is_not_a_path_on_this_site(self) -> None:
		for path in ("@evil.example/x", "//evil.example/x", "evil.example", ""):
			with self.subTest(path=path), self.assertRaises(ValueError):
				OAuthRelay("quickbooks").start(path)
		self.pilot.assert_not_called()

	def test_central_names_cannot_change_the_pilot_path(self) -> None:
		for api, method in (
			("../evil", "start"),
			("central.api.oauth", "start?x=1"),
			("central.api.oauth", "start/../../x"),
			("central..api", "start"),
			("central.api.", "start"),
			("Central.api", "start"),
			("central.api.oauth", ""),
		):
			with self.subTest(api=api, method=method), self.assertRaises(ValueError):
				OAuthRelay("quickbooks", api=api).call(method)
		self.pilot.assert_not_called()

	def test_exchange_sends_the_verifier_only_when_there_is_one(self) -> None:
		relay = OAuthRelay("quickbooks")
		relay.exchange_code({"verifier": None}, "c1")
		self.assertNotIn("code_verifier", self.pilot.call_args.args[1])
		relay.exchange_code({"verifier": "v"}, "c2")
		path, data = self.pilot.call_args.args
		self.assertEqual(path, pilot_path(oauth_relay.RELAY_API, "relay_token"))
		self.assertEqual(data["code_verifier"], "v")
		self.assertEqual(data["grant_type"], "authorization_code")

	def test_refresh_revoke_and_disconnect(self) -> None:
		relay = OAuthRelay("quickbooks")
		relay.refresh("r1", account_id="9130", webhook_secret="whsec_x")
		data = self.pilot.call_args.args[1]
		self.assertEqual(
			data,
			{
				"provider": "quickbooks",
				"grant_type": "refresh_token",
				"refresh_token": "r1",
				"account_id": "9130",
				"webhook_secret": "whsec_x",
			},
		)
		relay.refresh("r1", grant_type="authorization_code", code="c1")
		self.assertEqual(self.pilot.call_args.args[1]["grant_type"], "refresh_token")
		relay.revoke("r1")
		self.assertEqual(self.pilot.call_args.args[0], pilot_path(oauth_relay.RELAY_API, "relay_revoke"))
		relay.disconnect("9130")
		path, data = self.pilot.call_args.args
		self.assertEqual(path, pilot_path(oauth_relay.RELAY_API, "disconnect"))
		self.assertEqual(data["account_id"], "9130")

	def test_is_available(self) -> None:
		self.pilot.return_value = ["quickbooks"]  # an older Central sends a list
		self.assertTrue(OAuthRelay("quickbooks").is_available())
		self.assertFalse(OAuthRelay("xero").is_available())
		with patch.dict(frappe.conf, {"pilot_endpoint": None}):
			self.assertFalse(OAuthRelay("quickbooks").is_available())

	def test_active_providers_are_kept_under_a_key_that_every_process_shares(self) -> None:
		self.pilot.return_value = ["quickbooks"]
		oauth_relay.get_active_providers()
		self.assertEqual(
			frappe.cache.get_value(oauth_relay.PROVIDERS_KEY + oauth_relay.RELAY_API, use_local_cache=False),
			{"quickbooks": None},
		)
		oauth_relay.get_active_providers()
		self.pilot.assert_called_once()

	def test_is_available_is_false_when_central_does_not_answer(self) -> None:
		self.pilot.side_effect = frappe.ValidationError("down")
		with patch("frappe.log_error") as log:
			self.assertFalse(OAuthRelay("quickbooks").is_available())
		log.assert_called_once()

	def test_relay_refresh_of_a_connected_app(self) -> None:
		app = MagicMock(token_uri="frappe-cloud-relay:quickbooks")
		app.get_scopes.return_value = ["com.intuit.quickbooks.accounting"]
		cache = MagicMock()
		cache.get_password.return_value = "r1"
		oauth_relay.relay_refresh(app, cache)
		path, data = self.pilot.call_args.args
		self.assertEqual(path, pilot_path(oauth_relay.RELAY_API, "relay_token"))
		self.assertEqual(data["scope"], "com.intuit.quickbooks.accounting")


class TestVerifyWebhook(IntegrationTestCase):
	KEY = b"0123456789abcdef0123456789abcdef"
	SECRET = "whsec_" + base64.b64encode(KEY).decode()
	BODY = b'{"event": "updated"}'

	def headers(
		self, timestamp: int | str | None = None, key: bytes = KEY, message_id: str = "msg_1"
	) -> dict:
		timestamp = str(timestamp or int(time.time()))
		digest = hmac.new(key, f"{message_id}.{timestamp}.".encode() + self.BODY, hashlib.sha256).digest()
		return {
			"webhook-id": message_id,
			"webhook-timestamp": timestamp,
			"webhook-signature": "v1,old v1," + base64.b64encode(digest).decode(),
		}

	def test_accepts_central_signature(self) -> None:
		self.assertTrue(oauth_relay.verify_webhook(self.BODY, self.headers(), self.SECRET))

	def test_refuses_another_body_key_or_an_old_timestamp(self) -> None:
		self.assertFalse(oauth_relay.verify_webhook(b"{}", self.headers(), self.SECRET))
		self.assertFalse(oauth_relay.verify_webhook(self.BODY, self.headers(key=b"x" * 32), self.SECRET))
		old = int(time.time()) - oauth_relay.WEBHOOK_TOLERANCE - 1
		self.assertFalse(oauth_relay.verify_webhook(self.BODY, self.headers(old), self.SECRET))

	def test_refuses_a_bad_secret_or_missing_headers(self) -> None:
		self.assertFalse(oauth_relay.verify_webhook(self.BODY, self.headers(), "whsec_!!"))
		self.assertFalse(oauth_relay.verify_webhook(self.BODY, {}, self.SECRET))

	def test_refuses_an_empty_secret_id_or_a_too_long_timestamp(self) -> None:
		for name, headers, secret in (
			("empty secret", self.headers(key=b""), ""),
			("prefix only", self.headers(key=b""), "whsec_"),
			("no secret", self.headers(key=b""), None),
			("empty webhook-id", self.headers(message_id=""), self.SECRET),
			("5000 digits", self.headers("9" * 5000), self.SECRET),
			("13 digits", self.headers("0" * 3 + str(int(time.time()))), self.SECRET),
		):
			with self.subTest(name):
				self.assertFalse(oauth_relay.verify_webhook(self.BODY, headers, secret))
