# Copyright (c) 2022, Frappe Technologies Pvt. Ltd. and Contributors
# License: MIT. See LICENSE

import shutil
from base64 import b64encode
from pathlib import Path
from typing import TYPE_CHECKING
from unittest.mock import patch
from urllib.parse import parse_qs, urljoin, urlparse

import requests
from werkzeug.test import TestResponse

import frappe
from frappe.integrations.doctype.oauth_bearer_token.oauth_bearer_token import get_oauth_token_hash
from frappe.integrations.oauth2 import encode_params, get_openid_configuration, get_resource_url
from frappe.oauth import AUTHORIZATION_CODE_EXPIRY_SECONDS, OAuthWebRequestValidator, get_url_delimiter
from frappe.tests import IntegrationTestCase
from frappe.tests.test_api import get_test_client, make_request, suppress_stdout
from frappe.tests.utils import delete_committed_docs, make_test_records
from frappe.tests.utils.test_capabilities import TestService, requires_test_service
from frappe.utils import get_user_by_email
from frappe.utils.data import add_to_date, get_datetime
from frappe.utils.oauth import build_oauth_url

if TYPE_CHECKING:
	from frappe.integrations.doctype.social_login_key.social_login_key import SocialLoginKey


PKCE_CODE_VERIFIER = "dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk"
PKCE_CODE_CHALLENGE = "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM"


class FrappeRequestTestCase(IntegrationTestCase):
	@property
	def sid(self) -> str:
		if not getattr(self, "_sid", None):
			from frappe.auth import CookieManager, LoginManager
			from frappe.utils import set_request

			with patch.object(frappe.local, "request", None, create=True):
				set_request(path="/")
				frappe.local.cookie_manager = CookieManager()
				frappe.local.login_manager = LoginManager()
				frappe.local.login_manager.login_as(get_user_by_email("test@example.com"))
				self._sid = frappe.session.sid

		return self._sid

	def get(self, path: str, params: dict | None = None, **kwargs) -> TestResponse:
		return make_request(
			target=self.TEST_CLIENT.get, args=(path,), kwargs={"data": params, **kwargs}, site=self.site
		)

	def post(self, path, data, **kwargs) -> TestResponse:
		return make_request(
			target=self.TEST_CLIENT.post, args=(path,), kwargs={"data": data, **kwargs}, site=self.site
		)

	def put(self, path, data, **kwargs) -> TestResponse:
		return make_request(
			target=self.TEST_CLIENT.put, args=(path,), kwargs={"data": data, **kwargs}, site=self.site
		)

	def delete(self, path, **kwargs) -> TestResponse:
		return make_request(target=self.TEST_CLIENT.delete, args=(path,), kwargs=kwargs, site=self.site)


class TestOAuth20(FrappeRequestTestCase):
	site = frappe.local.site

	@staticmethod
	def _start_fresh_database_write():
		frappe.db.rollback()
		if frappe.db.db_type == "sqlite":
			# Acquire SQLite's writer slot before delete validation opens a read
			# snapshot that a finishing web request could invalidate.
			frappe.db.sql("DELETE FROM `tabOAuth Client` WHERE 1 = 0")

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		make_test_records("User")

		cls.form_header = {"content-type": "application/x-www-form-urlencoded"}
		cls.scope = "all openid"
		cls.redirect_uri = "http://localhost"

		# Set Frappe server URL reqired for id_token generation
		frappe_login_key: SocialLoginKey = frappe.new_doc("Social Login Key")
		frappe_login_key.get_social_login_provider("Frappe", initialize=True)
		frappe_login_key.base_url = frappe.utils.get_url()
		frappe_login_key.enable_social_login = 0
		if not frappe.db.exists("Social Login Key", frappe.scrub(frappe_login_key.provider_name)):
			frappe_login_key.insert()
			# a key left behind makes the login page fail on the site
			cls.addClassCleanup(delete_committed_docs, "Social Login Key", frappe_login_key.name)
		frappe.db.commit()

	def setUp(self):
		self.TEST_CLIENT = get_test_client()
		self.oauth_client = frappe.new_doc("OAuth Client")
		self.oauth_client.update(
			{
				"app_name": "_Test OAuth Client",
				"client_secret": "test_client_secret",
				"default_redirect_uri": "http://localhost",
				"docstatus": 0,
				"doctype": "OAuth Client",
				"grant_type": "Authorization Code",
				"name": "test_client_id",
				"redirect_uris": "http://localhost",
				"response_type": "Code",
				"scopes": "all openid",
				"skip_authorization": 1,
			}
		)
		self.oauth_client.insert()

		self.client_id = self.oauth_client.get("client_id")
		self.client_secret = self.oauth_client.get("client_secret")

	def get_authorization_code(self):
		self.TEST_CLIENT.set_cookie(key="sid", value=self.sid)
		resp = self.get(
			"/api/method/frappe.integrations.oauth2.authorize",
			{
				"client_id": self.client_id,
				"scope": self.scope,
				"response_type": "code",
				"redirect_uri": self.redirect_uri,
			},
			follow_redirects=True,
		)
		query = parse_qs(resp.request.environ["QUERY_STRING"])
		return query.get("code")[0]

	def get_bearer_token(self, headers=None, path=None, **params):
		auth_code = self.get_authorization_code()
		token_response = self.post(
			path or "/api/method/frappe.integrations.oauth2.get_token",
			headers=headers or self.get_client_auth_headers(),
			data={
				"grant_type": "authorization_code",
				"code": auth_code,
				"redirect_uri": self.redirect_uri,
				"client_id": self.client_id,
				"scope": self.scope,
				**params,
			},
		)
		return token_response.json

	def get_client_auth_headers(self, client_secret=None):
		client_secret = self.client_secret if client_secret is None else client_secret
		credentials = b64encode(f"{self.client_id}:{client_secret}".encode()).decode()
		return {**self.form_header, "Authorization": f"Basic {credentials}"}

	def _make_bearer_token(self):
		access_token = frappe.generate_hash()
		token = frappe.get_doc(
			doctype="OAuth Bearer Token",
			access_token=access_token,
			client=self.client_id,
			expires_in=3600,
			scopes=self.scope,
			status="Active",
			user=get_user_by_email("test@example.com"),
		).insert(ignore_permissions=True)
		return access_token, token

	def authenticate_client(self, headers=None, client_id=None, client_secret=None, **kwargs):
		request = frappe._dict(
			headers=headers or {},
			client_id=client_id,
			client_secret=client_secret,
			**kwargs,
		)
		return OAuthWebRequestValidator().authenticate_client(request)

	def tearDown(self):
		frappe.db.rollback()
		frappe.set_user("Administrator")
		client = self.oauth_client.name
		for doctype in ("OAuth Bearer Token", "OAuth Authorization Code"):
			delete_committed_docs(doctype, *frappe.get_all(doctype, {"client": client}, pluck="name"))
		delete_committed_docs("OAuth Client", client)

	def test_invalid_login(self):
		with suppress_stdout():
			self.assertFalse(check_valid_openid_response(client=self))

	def test_bearer_token_rejects_disabled_owner(self):
		access_token, _token = self._make_bearer_token()
		frappe.db.set_value("User", get_user_by_email("test@example.com"), "enabled", 0)
		request = frappe._dict()

		self.assertFalse(OAuthWebRequestValidator().validate_bearer_token(access_token, ["openid"], request))
		self.assertNotIn("user", request)

	def test_bearer_token_rejects_missing_owner(self):
		access_token, token = self._make_bearer_token()
		frappe.db.set_value("OAuth Bearer Token", token.name, "user", "missing@example.com")
		request = frappe._dict()

		self.assertFalse(OAuthWebRequestValidator().validate_bearer_token(access_token, ["openid"], request))
		self.assertNotIn("user", request)

	def test_openid_profile_post_body_token(self):
		access_token, _token = self._make_bearer_token()
		# The HTTP request runs in another thread and only sees committed fixtures.
		frappe.db.commit()  # nosemgrep

		openid_response = self.post(
			"/api/method/frappe.integrations.oauth2.openid_profile",
			headers=self.form_header,
			data={"access_token": access_token},
		)

		self.assertEqual(openid_response.status_code, 200)
		self.assertEqual(openid_response.json.get("email"), "test@example.com")

	def introspect(self, token, headers=None, **data):
		# The HTTP request runs in another thread and only sees committed fixtures.
		frappe.db.commit()  # nosemgrep: frappe-semgrep-rules.rules.frappe-manual-commit
		return self.post(
			"/api/method/frappe.integrations.oauth2.introspect_token",
			headers=headers or self.form_header,
			data={"token": token, **data},
		)

	def set_auth_method(self, method):
		self.oauth_client.db_set("token_endpoint_auth_method", method)

	def test_introspect_token_with_basic_credentials(self):
		access_token, _token = self._make_bearer_token()

		response = self.introspect(access_token, headers=self.get_client_auth_headers())

		self.assertEqual(response.status_code, 200)
		self.assertTrue(response.json.get("active"))
		self.assertEqual(response.json.get("client_id"), self.client_id)
		self.assertEqual(response.json.get("email"), "test@example.com")

	def test_introspect_token_with_post_body_credentials(self):
		self.set_auth_method("Client Secret Post")
		access_token, _token = self._make_bearer_token()

		response = self.introspect(access_token, client_id=self.client_id, client_secret=self.client_secret)

		self.assertEqual(response.status_code, 200)
		self.assertTrue(response.json.get("active"))
		self.assertEqual(response.json.get("client_id"), self.client_id)

	def test_introspect_unknown_token_is_inactive(self):
		self._make_bearer_token()
		cases = (
			(frappe.generate_hash(), "access_token"),
			(frappe.generate_hash(), "refresh_token"),
			("", "refresh_token"),
		)

		for token, token_type_hint in cases:
			with self.subTest(token=token, token_type_hint=token_type_hint):
				response = self.introspect(
					token,
					headers=self.get_client_auth_headers(),
					token_type_hint=token_type_hint,
				)

				self.assertEqual(response.status_code, 200)
				self.assertEqual(response.json, {"active": False})

	def test_introspect_token_rejects_missing_credentials(self):
		access_token, _token = self._make_bearer_token()

		for data in ({}, {"client_id": self.client_id}):
			response = self.introspect(access_token, **data)
			self.assertEqual(response.status_code, 401)
			self.assertEqual(response.json.get("error"), "invalid_client")

	def test_introspect_token_rejects_wrong_secret(self):
		access_token, _token = self._make_bearer_token()

		response = self.introspect(access_token, headers=self.get_client_auth_headers("wrong-secret"))
		self.assertEqual(response.status_code, 401)

		self.set_auth_method("Client Secret Post")
		response = self.introspect(access_token, client_id=self.client_id, client_secret="wrong-secret")
		self.assertEqual(response.status_code, 401)
		self.assertEqual(response.json.get("error"), "invalid_client")

	def test_introspect_token_non_ascii_secret_is_rejected_not_500(self):
		self.set_auth_method("Client Secret Post")
		access_token, _token = self._make_bearer_token()

		response = self.introspect(access_token, client_id=self.client_id, client_secret="sécret")

		self.assertEqual(response.status_code, 401)
		self.assertEqual(response.json.get("error"), "invalid_client")

	def test_introspect_token_rejects_basic_when_client_uses_post(self):
		self.set_auth_method("Client Secret Post")
		access_token, _token = self._make_bearer_token()

		response = self.introspect(access_token, headers=self.get_client_auth_headers())

		self.assertEqual(response.status_code, 401)

	def test_introspect_token_rejects_public_client(self):
		self.set_auth_method("None")
		access_token, _token = self._make_bearer_token()

		for data in ({"client_id": self.client_id}, {"client_id": self.client_id, "client_secret": ""}):
			response = self.introspect(access_token, **data)
			self.assertEqual(response.status_code, 401)

	def test_introspect_token_does_not_identify_client_from_token_alone(self):
		access_token, _token = self._make_bearer_token()
		self.set_auth_method("None")

		response = self.introspect(access_token)

		self.assertEqual(response.status_code, 401)

	def test_introspect_token_ignores_query_string_credentials(self):
		self.set_auth_method("Client Secret Post")
		access_token, _token = self._make_bearer_token()
		frappe.db.commit()  # nosemgrep: frappe-semgrep-rules.rules.frappe-manual-commit

		response = self.post(
			f"/api/method/frappe.integrations.oauth2.introspect_token?client_id={self.client_id}"
			f"&client_secret={self.client_secret}",
			headers=self.form_header,
			data={"token": access_token},
		)

		self.assertEqual(response.status_code, 401)

	def test_introspect_token_other_clients_token_is_inactive(self):
		other_client = frappe.copy_doc(self.oauth_client)
		other_client.name = "other_test_client_id"
		other_client.app_name = "_Test Other OAuth Client"
		other_client.client_secret = "other_test_client_secret"
		other_client.insert()
		access_token, _token = self._make_bearer_token()
		credentials = b64encode(f"{other_client.client_id}:other_test_client_secret".encode()).decode()

		try:
			response = self.introspect(
				access_token, headers={**self.form_header, "Authorization": f"Basic {credentials}"}
			)

			self.assertEqual(response.status_code, 200)
			self.assertEqual(response.json, {"active": False})
		finally:
			delete_committed_docs("OAuth Client", other_client.name)

	def test_introspect_token_reports_revoked_status_to_owner(self):
		access_token, token = self._make_bearer_token()
		token.db_set("status", "Revoked")

		response = self.introspect(access_token, headers=self.get_client_auth_headers())

		self.assertEqual(response.status_code, 200)
		self.assertFalse(response.json.get("active"))
		self.assertEqual(response.json.get("client_id"), self.client_id)

	def test_introspect_token_reports_expired_access_token_inactive(self):
		access_token, token = self._make_bearer_token()
		refresh_token = frappe.generate_hash()
		token.db_set(
			{
				"refresh_token": get_oauth_token_hash(refresh_token),
				"expiration_time": add_to_date(None, hours=-1),
			}
		)

		response = self.introspect(access_token, headers=self.get_client_auth_headers())

		self.assertEqual(response.status_code, 200)
		self.assertFalse(response.json.get("active"))
		self.assertEqual(response.json.get("client_id"), self.client_id)

		response = self.introspect(
			refresh_token, headers=self.get_client_auth_headers(), token_type_hint="refresh_token"
		)

		self.assertEqual(response.status_code, 200)
		self.assertTrue(response.json.get("active"))

	def test_introspect_token_unknown_token_is_inactive(self):
		response = self.introspect("this-token-does-not-exist", headers=self.get_client_auth_headers())

		self.assertEqual(response.status_code, 200)
		self.assertFalse(response.json.get("active"))
		self.assertIsNone(response.json.get("client_id"))

	def test_introspect_token_metadata_advertises_auth_methods(self):
		metadata = self.get("/.well-known/oauth-authorization-server").json
		self.assertEqual(
			metadata["introspection_endpoint_auth_methods_supported"],
			["client_secret_basic", "client_secret_post"],
		)

	def test_wellknown_serves_app_files(self):
		folder = Path(frappe.get_app_path("frappe", "www", ".well-known"))
		folder.mkdir(exist_ok=True)
		self.addCleanup(shutil.rmtree, folder)
		(folder / "test-challenge").write_text("token-123")

		response = self.get("/.well-known/test-challenge")
		self.assertEqual(response.status_code, 200)
		self.assertEqual(response.get_data(as_text=True), "token-123")
		self.assertEqual(response.mimetype, "text/plain")

		(folder / "mcp").mkdir()
		(folder / "mcp" / "server-card.json").write_text("{}")
		self.assertEqual(self.get("/.well-known/mcp/server-card.json").mimetype, "application/json")
		self.assertEqual(self.get("/.well-known/missing").status_code, 404)
		self.assertEqual(self.get("/.well-known/../hooks.py").status_code, 404)

	def test_authorize_post_preserves_parameters_through_login(self):
		params = {
			"client_id": self.client_id,
			"scope": self.scope,
			"response_type": "code",
			"redirect_uri": self.redirect_uri,
			"state": "opaque +/%?&= state",
		}

		response = self.post(
			"/api/method/frappe.integrations.oauth2.authorize",
			params,
			headers=self.form_header,
		)
		login_query = parse_qs(urlparse(response.location).query)
		redirect_query = parse_qs(urlparse(login_query["redirect-to"][0]).query)

		self.assertEqual(redirect_query, {key: [value] for key, value in params.items()})

	def test_authorize_post_rejects_unsupported_content_types(self):
		params = {
			"client_id": self.client_id,
			"scope": self.scope,
			"response_type": "code",
			"redirect_uri": self.redirect_uri,
		}

		for content_type, data in (
			("application/json", frappe.as_json(params)),
			("text/plain", encode_params(params)),
		):
			with self.subTest(content_type=content_type):
				response = self.post(
					"/api/method/frappe.integrations.oauth2.authorize",
					data,
					headers={"content-type": content_type},
				)

				self.assertEqual(response.status_code, 415)

	def test_missing_oauth_records_do_not_queue_messages(self):
		missing_name = frappe.generate_hash()
		validator = OAuthWebRequestValidator()
		request = frappe._dict(
			headers={},
			client_id=missing_name,
			client_secret=None,
			refresh_token=None,
			token=None,
		)
		validations = (
			(validator.validate_client_id, (missing_name, frappe._dict())),
			(validator.authenticate_client, (request,)),
			(validator.authenticate_client_id, (missing_name, frappe._dict())),
			(validator.validate_id_token, (missing_name, None, frappe._dict())),
			(validator.validate_jwt_bearer_token, (missing_name, None, frappe._dict())),
		)

		for validation, args in validations:
			with self.subTest(validation=validation.__name__):
				frappe.clear_messages()
				self.assertFalse(validation(*args))
				self.assertFalse(frappe.get_message_log())

	def test_confidential_client_authentication(self):
		basic_credentials = {"headers": self.get_client_auth_headers()}
		post_credentials = {"client_id": self.client_id, "client_secret": self.client_secret}
		for method, credentials, rejected_credentials in (
			("Client Secret Basic", basic_credentials, post_credentials),
			("Client Secret Post", post_credentials, basic_credentials),
		):
			with self.subTest(method=method):
				self.oauth_client.token_endpoint_auth_method = method
				self.oauth_client.save()
				self.assertTrue(self.authenticate_client(**credentials))
				self.assertFalse(self.authenticate_client(**rejected_credentials))

	def test_confidential_client_requires_valid_secret(self):
		for method, credentials in (
			("Client Secret Basic", {"headers": self.get_client_auth_headers("wrong-secret")}),
			(
				"Client Secret Post",
				{"client_id": self.client_id, "client_secret": "wrong-secret"},
			),
		):
			with self.subTest(method=method):
				self.oauth_client.token_endpoint_auth_method = method
				self.oauth_client.save()
				self.assertFalse(self.authenticate_client(**credentials))
				self.assertFalse(self.authenticate_client(client_id=self.client_id))

		self.oauth_client.token_endpoint_auth_method = "Client Secret Post"
		self.oauth_client.save()
		refresh_token = frappe.generate_hash()
		frappe.get_doc(
			doctype="OAuth Bearer Token",
			access_token=frappe.generate_hash(),
			refresh_token=refresh_token,
			client=self.client_id,
			expires_in=3600,
			scopes=self.scope,
			status="Active",
			user=get_user_by_email("test@example.com"),
		).insert(ignore_permissions=True)

		self.assertFalse(
			self.authenticate_client(client_secret=self.client_secret, refresh_token=refresh_token)
		)

	def test_duplicate_or_mismatched_client_authentication(self):
		headers = self.get_client_auth_headers()
		self.assertFalse(
			self.authenticate_client(
				headers=headers,
				client_id=self.client_id,
				client_secret=self.client_secret,
			)
		)
		self.assertFalse(self.authenticate_client(headers=headers, client_id="other-client"))

	def test_malformed_basic_authentication(self):
		malformed_credentials = (
			"not-base64",
			b64encode(b"\xff:secret").decode(),
			b64encode(b"client-without-secret").decode(),
			b64encode(b"client%ZZ:secret").decode(),
		)
		for credentials in malformed_credentials:
			with self.subTest(credentials=credentials):
				self.assertFalse(
					self.authenticate_client(
						headers={"Authorization": f"Basic {credentials}"},
						client_id=self.client_id,
						client_secret=self.client_secret,
					)
				)

		self.oauth_client.token_endpoint_auth_method = "None"
		self.oauth_client.save()
		self.assertFalse(
			self.authenticate_client(
				headers={"Authorization": "Basic not-base64"},
				client_id=self.client_id,
			)
		)

	def test_non_ascii_client_secret(self):
		client_secret = "sëcret"
		self.oauth_client.client_secret = client_secret
		for method, credentials in (
			("Client Secret Basic", {"headers": self.get_client_auth_headers(client_secret)}),
			(
				"Client Secret Post",
				{"client_id": self.client_id, "client_secret": client_secret},
			),
		):
			with self.subTest(method=method):
				self.oauth_client.token_endpoint_auth_method = method
				self.oauth_client.save()
				self.assertTrue(self.authenticate_client(**credentials))

	def test_public_client_authentication(self):
		self.oauth_client.token_endpoint_auth_method = "None"
		self.oauth_client.save()
		self.assertTrue(self.authenticate_client(client_id=self.client_id))
		self.assertFalse(self.authenticate_client(headers=self.get_client_auth_headers()))
		self.assertFalse(self.authenticate_client(client_id=self.client_id, client_secret=self.client_secret))

	def test_unknown_client_authentication_method(self):
		frappe.db.set_value(
			"OAuth Client",
			self.client_id,
			"token_endpoint_auth_method",
			"Unsupported",
		)
		frappe.clear_document_cache("OAuth Client", self.client_id)

		self.assertFalse(self.authenticate_client(headers=self.get_client_auth_headers()))

	def test_basic_client_auth_on_every_route_form(self):
		"""Basic client credentials must not be rejected as an API key/secret pair."""
		update_client_for_auth_code_grant(self.client_id)

		for path in (
			"/api/method/frappe.integrations.oauth2.get_token",
			"/api/v1/method/frappe.integrations.oauth2.get_token",
			"/api/v2/method/frappe.integrations.oauth2.get_token",
		):
			with self.subTest(path=path):
				self.assertTrue(self.get_bearer_token(path=path).get("access_token"))

	def test_login_using_authorization_code(self):
		update_client_for_auth_code_grant(self.client_id)

		bearer_token = self.get_bearer_token()

		self.assertTrue(bearer_token.get("access_token"))
		self.assertTrue(bearer_token.get("expires_in"))
		self.assertTrue(bearer_token.get("id_token"))
		self.assertTrue(bearer_token.get("refresh_token"))
		self.assertTrue(bearer_token.get("scope"))
		self.assertTrue(bearer_token.get("token_type") == "Bearer")
		self.assertTrue(
			check_valid_openid_response(access_token=bearer_token.get("access_token"), client=self)
		)

		decoded_token = self.decode_id_token(bearer_token.get("id_token"))
		self.assertEqual(decoded_token["email"], "test@example.com")

	def authorize(self, method="authorize", **params):
		self.TEST_CLIENT.set_cookie(key="sid", value=self.sid)
		query = encode_params(
			{
				"client_id": self.client_id,
				"scope": self.scope,
				"response_type": "code",
				"redirect_uri": self.redirect_uri,
				**params,
			}
		)
		send = self.get if method == "authorize" else self.post
		response = send(f"/api/method/frappe.integrations.oauth2.{method}?{query}", {})
		return parse_qs(urlparse(response.location).query)

	def refresh(self, refresh_token):
		return self.post(
			"/api/method/frappe.integrations.oauth2.get_token",
			headers=self.get_client_auth_headers(),
			data={"grant_type": "refresh_token", "refresh_token": refresh_token},
		)

	def test_validate_sign_in_hook_refuses_codes_and_tokens(self):
		update_client_for_auth_code_grant(self.client_id)
		bearer_token = self.get_bearer_token()
		code = self.get_authorization_code()

		with self.patch_hooks({"validate_sign_in": [f"{__name__}.refuse_oauth_clients"]}):
			for skip_authorization in (1, 0):
				self.oauth_client.reload().db_set("skip_authorization", skip_authorization, commit=True)
				query = self.authorize(state="opaque")
				self.assertEqual(query, {"error": ["access_denied"], "state": ["opaque"]})
			query = self.authorize("approve", state="opaque")
			self.assertEqual(query, {"error": ["access_denied"], "state": ["opaque"]})

			exchanged = self.post(
				"/api/method/frappe.integrations.oauth2.get_token",
				headers=self.get_client_auth_headers(),
				data={
					"grant_type": "authorization_code",
					"code": code,
					"redirect_uri": self.redirect_uri,
				},
			)
			refreshed = self.refresh(bearer_token["refresh_token"])

			for response in (exchanged, refreshed):
				self.assertEqual(response.json.get("error"), "invalid_grant")
				self.assertNotIn("Account closed", response.text)

		self.assertIn("code", self.authorize("approve"))
		self.assertTrue(self.refresh(bearer_token["refresh_token"]).json.get("access_token"))

	def test_get_oauth_claims_hook_replaces_claims(self):
		update_client_for_auth_code_grant(self.client_id)
		expected = {"sub": f"person-{self.client_id}", "email": "person@example.com"}

		with self.patch_hooks({"get_oauth_claims": [f"{__name__}.person_claims"]}):
			bearer_token = self.get_bearer_token()
			id_token = self.decode_id_token(bearer_token["id_token"])
			userinfo = self.get(
				"/api/method/frappe.integrations.oauth2.openid_profile",
				headers={"Authorization": f"Bearer {bearer_token['access_token']}"},
			).json
			introspection = self.introspect(
				bearer_token["access_token"], headers=self.get_client_auth_headers()
			).json

			for claims in (id_token, userinfo, introspection):
				self.assertEqual({key: claims.get(key) for key in expected}, expected)
				self.assertEqual(claims["iss"], frappe.utils.get_url())
				self.assertNotIn("roles", claims)

			self.assertIn("code", self.authorize(id_token_hint=bearer_token["id_token"]))

		self.assertNotIn("code", self.authorize(id_token_hint=bearer_token["id_token"]))

	def test_id_token_hint_matches_the_session_user(self):
		update_client_for_auth_code_grant(self.client_id)
		id_token = self.get_bearer_token()["id_token"]

		self.assertIn("code", self.authorize(id_token_hint=id_token))

		self._sid = None
		with patch(f"{__name__}.get_user_by_email", return_value="Administrator"):
			self.assertNotIn("code", self.authorize(id_token_hint=id_token))

	def test_invalid_refresh_token_does_not_leak_lookup(self):
		# The request thread needs to see the client created in setUp.
		frappe.db.commit()  # nosemgrep: frappe-semgrep-rules.rules.frappe-manual-commit
		refresh_response = self.post(
			"/api/method/frappe.integrations.oauth2.get_token",
			headers=self.get_client_auth_headers(),
			data={
				"grant_type": "refresh_token",
				"refresh_token": frappe.generate_hash(),
				"client_id": self.client_id,
			},
		)

		self.assertEqual(refresh_response.json.get("error"), "invalid_grant")
		self.assertNotIn("_server_messages", refresh_response.json)

	def test_refresh_token_is_bound_to_client(self):
		update_client_for_auth_code_grant(self.client_id)
		bearer_token = self.get_bearer_token()

		refresh_response = self.post(
			"/api/method/frappe.integrations.oauth2.get_token",
			headers=self.get_client_auth_headers(),
			data={
				"grant_type": "refresh_token",
				"refresh_token": bearer_token["refresh_token"],
			},
		)
		self.assertEqual(refresh_response.status_code, 200)
		refreshed_token = refresh_response.json
		self.assertNotEqual(refreshed_token["refresh_token"], bearer_token["refresh_token"])

		other_client = frappe.copy_doc(self.oauth_client)
		other_client.name = "other_test_client_id"
		other_client.client_secret = "other_test_client_secret"
		other_client.insert()
		# The HTTP request runs in another thread and only sees committed fixtures.
		frappe.db.commit()  # nosemgrep: frappe-semgrep-rules.rules.frappe-manual-commit
		credentials = b64encode(f"{other_client.client_id}:{other_client.client_secret}".encode()).decode()

		try:
			with self.assertRaises(frappe.DoesNotExistError):
				OAuthWebRequestValidator().get_original_scopes(
					refreshed_token["refresh_token"],
					frappe._dict(client={"name": other_client.name}),
				)
			response = self.post(
				"/api/method/frappe.integrations.oauth2.get_token",
				headers={**self.form_header, "Authorization": f"Basic {credentials}"},
				data={
					"grant_type": "refresh_token",
					"refresh_token": refreshed_token["refresh_token"],
				},
			)
		finally:
			delete_committed_docs("OAuth Client", other_client.name)

		self.assertEqual(response.status_code, 400)
		self.assertEqual(response.json.get("error"), "invalid_grant")
		self.assertEqual(
			frappe.db.get_value(
				"OAuth Bearer Token",
				{
					"refresh_token": get_oauth_token_hash(refreshed_token["refresh_token"]),
					"client": self.client_id,
				},
				"status",
			),
			"Active",
		)

	def test_public_client_requires_pkce(self):
		update_client_for_auth_code_grant(self.client_id, public=True)

		self.TEST_CLIENT.set_cookie(key="sid", value=self.sid)
		response = self.get(
			"/api/method/frappe.integrations.oauth2.authorize",
			{
				"client_id": self.client_id,
				"scope": self.scope,
				"response_type": "code",
				"redirect_uri": self.redirect_uri,
			},
			follow_redirects=True,
		)

		self.assertEqual(response.status_code, 400)
		self.assertEqual(response.json["error"], "invalid_request")
		self.assertEqual(response.json["description"], "Code challenge required.")

	def test_code_client_cannot_use_implicit_response_types(self):
		update_client_for_auth_code_grant(self.client_id, public=True)

		self.TEST_CLIENT.set_cookie(key="sid", value=self.sid)
		for response_type in ("id_token token", "id_token", "code token id_token"):
			with self.subTest(response_type=response_type):
				response = self.get(
					"/api/method/frappe.integrations.oauth2.authorize",
					{
						"client_id": self.client_id,
						"scope": self.scope,
						"response_type": response_type,
						"redirect_uri": self.redirect_uri,
						"nonce": frappe.generate_hash(),
					},
				)

				self.assertEqual(response.status_code, 400)
				self.assertEqual(response.json["error"], "unauthorized_client")

	def test_public_client_rejects_invalid_pkce_verifier(self):
		response = self.request_pkce_token("invalid-verifier")

		self.assertEqual(response.status_code, 400)
		self.assertEqual(response.json["error"], "invalid_grant")

	def test_public_client_rejects_missing_pkce_verifier(self):
		response = self.request_pkce_token(None)

		self.assertEqual(response.status_code, 400)
		self.assertEqual(response.json["error"], "invalid_request")

	def test_public_client_accepts_valid_s256_pkce_verifier(self):
		response = self.request_pkce_token(PKCE_CODE_VERIFIER)

		self.assertTrue(response.json.get("access_token"))
		self.assertTrue(response.json.get("id_token"))

	def test_confidential_client_accepts_valid_s256_pkce_verifier(self):
		response = self.request_pkce_token(PKCE_CODE_VERIFIER, public=False)

		self.assertEqual(response.status_code, 200)
		self.assertTrue(response.json.get("access_token"))
		self.assertTrue(response.json.get("id_token"))

	def test_confidential_client_rejects_invalid_or_missing_pkce_verifier(self):
		for verifier, expected_error in (
			("invalid-verifier", "invalid_grant"),
			(None, "invalid_request"),
		):
			with self.subTest(code_verifier=verifier):
				response = self.request_pkce_token(verifier, public=False)

				self.assertEqual(response.status_code, 400)
				self.assertEqual(response.json["error"], expected_error)

	def test_confidential_client_rejects_unsolicited_pkce_verifier(self):
		for verifier in (PKCE_CODE_VERIFIER, ""):
			with self.subTest(code_verifier=verifier):
				response = self.request_pkce_token(verifier, public=False, code_challenge=None)

				self.assertEqual(response.status_code, 400)
				self.assertEqual(response.json["error"], "invalid_grant")
				self.assertIsNone(response.json.get("access_token"))

	def test_confidential_client_without_pkce_succeeds(self):
		response = self.request_pkce_token(None, public=False, code_challenge=None)

		self.assertEqual(response.status_code, 200)
		self.assertTrue(response.json.get("access_token"))

	def request_pkce_token(self, code_verifier, *, public=True, code_challenge=PKCE_CODE_CHALLENGE):
		update_client_for_auth_code_grant(self.client_id, public=public)

		self.TEST_CLIENT.set_cookie(key="sid", value=self.sid)
		auth_params = {
			"client_id": self.client_id,
			"scope": self.scope,
			"response_type": "code",
			"redirect_uri": self.redirect_uri,
		}
		if code_challenge is not None:
			auth_params.update(
				{
					"code_challenge_method": "S256",
					"code_challenge": code_challenge,
				}
			)
		response = self.get(
			"/api/method/frappe.integrations.oauth2.authorize",
			auth_params,
			follow_redirects=True,
		)
		query = parse_qs(response.request.environ["QUERY_STRING"])

		return self.post(
			"/api/method/frappe.integrations.oauth2.get_token",
			headers=self.form_header if public else self.get_client_auth_headers(),
			data={
				"grant_type": "authorization_code",
				"code": query["code"][0],
				"redirect_uri": self.redirect_uri,
				"client_id": self.client_id,
				"scope": self.scope,
				**({"code_verifier": code_verifier} if code_verifier is not None else {}),
			},
		)

	def test_expired_authorization_code_is_rejected(self):
		update_client_for_auth_code_grant(self.client_id)
		self.TEST_CLIENT.set_cookie(key="sid", value=self.sid)

		issued_at = get_datetime("2026-01-01 00:00:00")
		with self.freeze_time(issued_at):
			resp = self.get(
				"/api/method/frappe.integrations.oauth2.authorize",
				{
					"client_id": self.client_id,
					"scope": self.scope,
					"response_type": "code",
					"redirect_uri": self.redirect_uri,
				},
				follow_redirects=True,
			)
		query = parse_qs(resp.request.environ["QUERY_STRING"])
		auth_code = query.get("code")[0]

		frappe.db.commit()  # nosemgrep: frappe-semgrep-rules.rules.frappe-manual-commit

		self.assertEqual(
			frappe.db.get_value("OAuth Authorization Code", auth_code, "expiration_time"),
			add_to_date(issued_at, seconds=AUTHORIZATION_CODE_EXPIRY_SECONDS, as_datetime=True),
		)

		# 20 minutes later: past the 10-minute expiry window.
		with self.freeze_time(add_to_date(issued_at, minutes=20)):
			token_response = self.post(
				"/api/method/frappe.integrations.oauth2.get_token",
				headers=self.get_client_auth_headers(),
				data={
					"grant_type": "authorization_code",
					"code": auth_code,
					"redirect_uri": self.redirect_uri,
					"client_id": self.client_id,
					"scope": self.scope,
				},
			)

		self.assertEqual(token_response.status_code, 400)
		self.assertEqual(token_response.json.get("error"), "invalid_grant")
		self.assertIsNone(token_response.json.get("access_token"))

		# Refresh this thread's transaction snapshot again: the get_token request
		# above ran (and committed the validity flip) on its own thread/connection.
		frappe.db.commit()  # nosemgrep: frappe-semgrep-rules.rules.frappe-manual-commit

		# The expired code must also now be marked Invalid, so it can't be
		# redeemed later even if a client retries after obtaining a fresh clock.
		self.assertEqual(frappe.db.get_value("OAuth Authorization Code", auth_code, "validity"), "Invalid")

	def test_authorization_code_rejects_mismatched_redirect_uri(self):
		client = update_client_for_auth_code_grant(self.client_id)
		other_redirect_uri = "http://localhost:8001"
		# Register a second redirect_uri on the same client so both are valid
		# for the client in general, but the code is only bound to one.
		client.redirect_uris = get_url_delimiter().join([self.redirect_uri, other_redirect_uri])
		client.save()
		frappe.db.commit()  # nosemgrep: frappe-semgrep-rules.rules.frappe-manual-commit

		self.TEST_CLIENT.set_cookie(key="sid", value=self.sid)
		resp = self.get(
			"/api/method/frappe.integrations.oauth2.authorize",
			{
				"client_id": self.client_id,
				"scope": self.scope,
				"response_type": "code",
				"redirect_uri": self.redirect_uri,
			},
			follow_redirects=True,
		)
		query = parse_qs(resp.request.environ["QUERY_STRING"])
		auth_code = query.get("code")[0]

		# Redeeming with a *different but still client-registered* redirect_uri
		# must fail: the code is bound to the exact URI it was issued for.
		mismatched_response = self.post(
			"/api/method/frappe.integrations.oauth2.get_token",
			headers=self.get_client_auth_headers(),
			data={
				"grant_type": "authorization_code",
				"code": auth_code,
				"redirect_uri": other_redirect_uri,
				"client_id": self.client_id,
				"scope": self.scope,
			},
		)
		self.assertEqual(mismatched_response.status_code, 400)
		self.assertIsNone(mismatched_response.json.get("access_token"))

		# Redeeming with the exact issuing redirect_uri still works.
		correct_response = self.post(
			"/api/method/frappe.integrations.oauth2.get_token",
			headers=self.get_client_auth_headers(),
			data={
				"grant_type": "authorization_code",
				"code": auth_code,
				"redirect_uri": self.redirect_uri,
				"client_id": self.client_id,
				"scope": self.scope,
			},
		)
		self.assertTrue(correct_response.json.get("access_token"))

	def test_revoke_token_with_incorrect_hint(self):
		bearer_token = self.get_bearer_token()
		revoke_token_response = self.post(
			"/api/method/frappe.integrations.oauth2.revoke_token",
			headers=self.get_client_auth_headers(),
			data={"token": bearer_token.get("access_token"), "token_type_hint": "refresh_token"},
		)

		self.assertEqual(revoke_token_response.status_code, 200)
		self.assertFalse(
			check_valid_openid_response(access_token=bearer_token.get("access_token"), client=self)
		)

	def test_client_cannot_revoke_another_clients_token(self):
		other_client = frappe.copy_doc(self.oauth_client)
		other_client.name = "other_test_client_id"
		other_client.app_name = "_Test Other OAuth Client"
		other_client.client_secret = "other_test_client_secret"
		other_client.insert()

		access_token = frappe.generate_hash()
		other_token = frappe.get_doc(
			{
				"doctype": "OAuth Bearer Token",
				"access_token": access_token,
				"client": other_client.name,
				"expires_in": 3600,
				"scopes": self.scope,
				"status": "Active",
				"user": get_user_by_email("test@example.com"),
			}
		).insert(ignore_permissions=True)

		# The HTTP request runs in another thread and only sees committed fixtures.
		frappe.db.commit()  # nosemgrep: frappe-semgrep-rules.rules.frappe-manual-commit

		try:
			revoke_token_response = self.post(
				"/api/method/frappe.integrations.oauth2.revoke_token",
				headers=self.get_client_auth_headers(),
				data={"token": access_token},
			)

			self.assertEqual(revoke_token_response.status_code, 200)
			self.assertEqual(frappe.db.get_value("OAuth Bearer Token", other_token.name, "status"), "Active")
		finally:
			delete_committed_docs("OAuth Bearer Token", other_token.name)
			delete_committed_docs("OAuth Client", other_client.name)

	def test_resource_owner_password_credentials_grant_is_rejected(self):
		client = frappe.get_doc("OAuth Client", self.client_id)
		client.grant_type = "Authorization Code"
		client.response_type = "Code"
		client.save()
		frappe.db.commit()

		# Resource Owner Password Credentials Grant is not supported: validate_user
		# always rejects, so no token is issued even with valid client credentials.
		token_response = self.post(
			"/api/method/frappe.integrations.oauth2.get_token",
			data={
				"grant_type": "password",
				"username": "test@example.com",
				"password": "Eastern_43A1W",
				"client_id": self.client_id,
				"scope": self.scope,
			},
			headers=self.get_client_auth_headers(),
		)

		self.assertEqual(token_response.status_code, 400)
		self.assertEqual(token_response.json.get("error"), "invalid_grant")

	@requires_test_service(TestService.WEB_SERVER)
	def test_login_using_implicit_token(self):
		oauth_client = frappe.get_doc("OAuth Client", self.client_id)
		oauth_client.grant_type = "Implicit"
		oauth_client.response_type = "Token"
		oauth_client.save()
		oauth_client_before = oauth_client.get_doc_before_save()
		frappe.db.commit()

		redirect_destination = None
		with requests.Session() as session:
			login(session)

			# Go to Authorize url
			try:
				session.get(
					get_full_url("/api/method/frappe.integrations.oauth2.authorize"),
					params=encode_params(
						{
							"client_id": self.client_id,
							"scope": self.scope,
							"response_type": "token",
							"redirect_uri": self.redirect_uri,
						}
					),
					timeout=30,
				)
			except requests.exceptions.ConnectionError as ex:
				redirect_destination = ex.request.url

		# The web requests committed the token using another connection. Release
		# this process's older SQLite snapshot before reading and writing again.
		frappe.db.rollback()

		response_dict = parse_qs(urlparse(redirect_destination).fragment)

		self.assertTrue(response_dict.get("access_token"))
		self.assertTrue(response_dict.get("expires_in"))
		self.assertTrue(response_dict.get("scope"))
		self.assertTrue(response_dict.get("token_type"))
		self.assertTrue(check_valid_openid_response(response_dict.get("access_token")[0]))
		self._start_fresh_database_write()
		oauth_client.delete(force=True)
		oauth_client_before.insert()
		frappe.db.commit()

	def test_openid_code_id_token(self):
		update_client_for_auth_code_grant(self.client_id)
		nonce = frappe.generate_hash()

		# Go to Authorize url
		self.TEST_CLIENT.set_cookie(key="sid", value=self.sid)
		resp = self.get(
			"/api/method/frappe.integrations.oauth2.authorize",
			{
				"client_id": self.client_id,
				"scope": self.scope,
				"response_type": "code",
				"redirect_uri": self.redirect_uri,
				"nonce": nonce,
			},
			follow_redirects=True,
		)

		# Get authorization code from redirected URL
		query = parse_qs(resp.request.environ["QUERY_STRING"])
		auth_code = query.get("code")[0]

		# Request for bearer token
		token_response = self.post(
			"/api/method/frappe.integrations.oauth2.get_token",
			headers=self.get_client_auth_headers(),
			data=encode_params(
				{
					"grant_type": "authorization_code",
					"code": auth_code,
					"redirect_uri": self.redirect_uri,
					"client_id": self.client_id,
					"scope": self.scope,
				}
			),
		)

		# Parse bearer token json
		bearer_token = token_response.json

		payload = self.decode_id_token(bearer_token.get("id_token"))
		self.assertEqual(payload["email"], "test@example.com")

		self.assertTrue(payload.get("nonce") == nonce)

	def test_issuer_follows_host_name(self):
		from frappe.utils import set_request

		with (
			patch.object(frappe.local, "request", None, create=True),
			patch.dict(frappe.local.conf, {"host_name": "https://example.com:8443"}),
			patch.object(frappe, "get_value", return_value=None),
		):
			set_request(path="/.well-known/openid-configuration")
			self.assertEqual(get_openid_configuration().json["issuer"], "https://example.com:8443")
			self.assertEqual(get_resource_url(), "https://example.com:8443")

	def test_build_oauth_url(self):
		self.assertEqual(build_oauth_url("https://example.com", "/endpoint"), "https://example.com/endpoint")

		self.assertEqual(build_oauth_url("https://example.com"), "https://example.com")

		self.assertEqual(build_oauth_url("https://example.com", None), "https://example.com")

		self.assertEqual(
			build_oauth_url("https://example.com", "//endpoint.com/test"),
			"https://example.com//endpoint.com/test",
		)

		self.assertEqual(
			build_oauth_url("https://example.com", "http://endpoint.com/test"), "http://endpoint.com/test"
		)

		self.assertEqual(
			build_oauth_url("https://example.com", "https://endpoint.com"), "https://endpoint.com"
		)

		self.assertEqual(build_oauth_url("https://example.com", ""), "https://example.com")

	def decode_id_token(self, id_token):
		import jwt

		return jwt.decode(
			id_token,
			audience=self.client_id,
			key=self.client_secret,
			algorithms=["HS256"],
			options={"verify_signature": True, "require": ["exp", "iat", "aud"]},
		)


def refuse_oauth_clients(user, client):
	if client:
		frappe.throw("Account closed")  # nosemgrep


def person_claims(user, client, claims):
	return {"sub": f"person-{client}", "email": "person@example.com", "iss": "https://other.example.com"}


def check_valid_openid_response(access_token=None, client: "FrappeRequestTestCase" = None):
	"""Return True for valid response."""
	# Use token in header
	headers = {}
	URL = "/api/method/frappe.integrations.oauth2.openid_profile"

	if access_token:
		headers["Authorization"] = f"Bearer {access_token}"

	# check openid for email test@example.com
	if client:
		openid_response = client.get(URL, headers=headers)
		return openid_response.status_code == 200

	with requests.get(get_full_url(URL), headers=headers, timeout=30) as openid_response:
		return openid_response.status_code == 200


def login(session):
	session.post(get_full_url("/api/method/login"), data={"usr": "test@example.com", "pwd": "Eastern_43A1W"})


def get_full_url(endpoint):
	"""Turn '/endpoint' into 'http://127.0.0.1:8000/endpoint'."""
	return urljoin(frappe.utils.get_url(), endpoint)


def update_client_for_auth_code_grant(client_id, public=False):
	client = frappe.get_doc("OAuth Client", client_id)
	client.grant_type = "Authorization Code"
	client.response_type = "Code"
	if public:
		client.token_endpoint_auth_method = "None"
	client.save()
	frappe.db.commit()
	return client
