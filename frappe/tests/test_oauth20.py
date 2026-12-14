# Copyright (c) 2022, Frappe Technologies Pvt. Ltd. and Contributors
# License: MIT. See LICENSE

import shutil
from pathlib import Path
from typing import TYPE_CHECKING
from unittest.mock import patch
from urllib.parse import parse_qs, urljoin, urlparse

import requests
from werkzeug.test import TestResponse

import frappe
from frappe.integrations.oauth2 import encode_params
from frappe.oauth import OAuthWebRequestValidator
from frappe.tests import IntegrationTestCase
from frappe.tests.test_api import get_test_client, make_request, suppress_stdout
from frappe.tests.utils import make_test_records
from frappe.tests.utils.test_capabilities import TestService, requires_test_service
from frappe.utils.oauth import build_oauth_url

if TYPE_CHECKING:
	from frappe.integrations.doctype.social_login_key.social_login_key import SocialLoginKey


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
				frappe.local.login_manager.login_as("test@example.com")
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
		frappe_login_key.insert(ignore_if_duplicate=True)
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

	def tearDown(self):
		self._start_fresh_database_write()
		self.oauth_client.delete(force=True)
		frappe.db.rollback()

	def _make_bearer_token(self):
		access_token = frappe.generate_hash()
		token = frappe.get_doc(
			doctype="OAuth Bearer Token",
			access_token=access_token,
			client=self.client_id,
			expires_in=3600,
			scopes=self.scope,
			status="Active",
			user="test@example.com",
		).insert(ignore_permissions=True)
		return access_token, token

	def test_bearer_token_rejects_disabled_owner(self):
		access_token, _token = self._make_bearer_token()
		frappe.db.set_value("User", "test@example.com", "enabled", 0)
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

	def test_invalid_login(self):
		with suppress_stdout():
			self.assertFalse(check_valid_openid_response(client=self))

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

	def test_login_using_authorization_code(self):
		update_client_for_auth_code_grant(self.client_id)

<<<<<<< HEAD
		# Go to Authorize url
=======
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
			other_client.delete(force=True)
			frappe.db.commit()  # nosemgrep: frappe-semgrep-rules.rules.frappe-manual-commit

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

>>>>>>> bf8ed1a (test(oauth): reject PKCE verifier without a code challenge)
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

		# Request for bearer token
		token_response = self.post(
			"/api/method/frappe.integrations.oauth2.get_token",
			headers=self.form_header,
			data={
				"grant_type": "authorization_code",
				"code": auth_code,
				"redirect_uri": self.redirect_uri,
				"client_id": self.client_id,
				"scope": self.scope,
			},
		)

		# Parse bearer token json
		bearer_token = token_response.json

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

	def test_login_using_authorization_code_with_pkce(self):
		update_client_for_auth_code_grant(self.client_id)

		# Go to Authorize url
		self.TEST_CLIENT.set_cookie(key="sid", value=self.sid)
		resp = self.get(
			"/api/method/frappe.integrations.oauth2.authorize",
			{
				"client_id": self.client_id,
				"scope": self.scope,
				"response_type": "code",
				"redirect_uri": self.redirect_uri,
				"code_challenge_method": "S256",
				"code_challenge": "21XaP8MJjpxCMRxgEzBP82sZ73PRLqkyBUta1R309J0",
			},
			follow_redirects=True,
		)

		# Get authorization code from redirected URL
		query = parse_qs(resp.request.environ["QUERY_STRING"])
		auth_code = query.get("code")[0]

		# Request for bearer token
		token_response = self.post(
			"/api/method/frappe.integrations.oauth2.get_token",
			headers=self.form_header,
			data={
				"grant_type": "authorization_code",
				"code": auth_code,
				"redirect_uri": self.redirect_uri,
				"client_id": self.client_id,
				"scope": self.scope,
				"code_verifier": "420",
			},
		)

		# Parse bearer token json
		bearer_token = token_response.json

		self.assertTrue(bearer_token.get("access_token"))
		self.assertTrue(bearer_token.get("id_token"))

		decoded_token = self.decode_id_token(bearer_token.get("id_token"))
		self.assertEqual(decoded_token["email"], "test@example.com")

	def test_revoke_token(self):
		client = frappe.get_doc("OAuth Client", self.client_id)
		client.grant_type = "Authorization Code"
		client.response_type = "Code"
		client.save()
		frappe.db.commit()

		# Go to Authorize url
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

		# Get authorization code from redirected URL
		query = parse_qs(resp.request.environ["QUERY_STRING"])
		auth_code = query.get("code")[0]

		# Request for bearer token
		token_response = self.post(
			"/api/method/frappe.integrations.oauth2.get_token",
			headers=self.form_header,
			data={
				"grant_type": "authorization_code",
				"code": auth_code,
				"redirect_uri": self.redirect_uri,
				"client_id": self.client_id,
			},
		)

		# Parse bearer token json
		bearer_token = token_response.json

		# Revoke Token
		revoke_token_response = self.post(
			"/api/method/frappe.integrations.oauth2.revoke_token",
			headers=self.form_header,
			data={"token": bearer_token.get("access_token")},
		)

		self.assertTrue(revoke_token_response.status_code == 200)

		# Check revoked token
		self.assertFalse(
			check_valid_openid_response(access_token=bearer_token.get("access_token"), client=self)
		)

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
			headers=self.form_header,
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
			headers=self.form_header,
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


def update_client_for_auth_code_grant(client_id):
	client = frappe.get_doc("OAuth Client", client_id)
	client.grant_type = "Authorization Code"
	client.response_type = "Code"
	client.save()
	frappe.db.commit()
	return client
