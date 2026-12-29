# Copyright (c) 2015, Frappe Technologies and Contributors
# License: MIT. See LICENSE
import frappe
from frappe.integrations.doctype.oauth_bearer_token.oauth_bearer_token import get_oauth_token_hash
from frappe.patches.v16_0.hash_oauth_bearer_tokens import execute as hash_existing_tokens
from frappe.tests import IntegrationTestCase
from frappe.utils import sha256_hash


class TestOAuthBearerToken(IntegrationTestCase):
	def test_tokens_are_hashed_before_insert(self):
		access_token = frappe.generate_hash()
		refresh_token = frappe.generate_hash()

		token = make_bearer_token(access_token, refresh_token)

		self.assertNotIn(token.name, (access_token, sha256_hash(access_token)))
		self.assertEqual(token.access_token, sha256_hash(access_token))
		self.assertEqual(token.refresh_token, sha256_hash(refresh_token))
		self.assertIsNone(get_oauth_token_hash(""))

	def test_refresh_token_is_looked_up_by_hash(self):
		from frappe.oauth import OAuthWebRequestValidator

		owning_client = make_oauth_client()
		refresh_token = frappe.generate_hash()
		make_bearer_token(frappe.generate_hash(), refresh_token, client=owning_client.name)
		request = frappe._dict(client={"name": owning_client.name})
		validator = OAuthWebRequestValidator()

		self.assertEqual(validator.get_original_scopes(refresh_token, request), "all openid")
		self.assertTrue(
			validator.validate_refresh_token(
				refresh_token, frappe._dict(client_id=owning_client.name), request
			)
		)
		self.assertEqual(request.user, "Administrator")

	def test_empty_refresh_token_is_rejected(self):
		from frappe.oauth import OAuthWebRequestValidator

		owning_client = make_oauth_client()
		make_bearer_token(frappe.generate_hash(), None, client=owning_client.name)
		request = frappe._dict()

		self.assertFalse(
			OAuthWebRequestValidator().validate_refresh_token(
				"", frappe._dict(client_id=owning_client.name), request
			)
		)
		self.assertNotIn("user", request)

	def test_refresh_token_rejects_missing_client(self):
		from frappe.oauth import OAuthWebRequestValidator

		owning_client = make_oauth_client()
		refresh_token = frappe.generate_hash()
		make_bearer_token(frappe.generate_hash(), refresh_token, client=owning_client.name)
		request = frappe._dict()
		validator = OAuthWebRequestValidator()

		self.assertFalse(validator.validate_refresh_token(refresh_token, None, request))
		self.assertNotIn("user", request)

	def test_refresh_token_rejects_mismatched_client(self):
		"""A refresh token issued to one OAuth client must not be redeemable by another (RFC 6749 §6)."""
		from frappe.oauth import OAuthWebRequestValidator

		owning_client = make_oauth_client()
		other_client = make_oauth_client()
		refresh_token = frappe.generate_hash()
		make_bearer_token(frappe.generate_hash(), refresh_token, client=owning_client.name)
		request = frappe._dict()
		validator = OAuthWebRequestValidator()

		self.assertFalse(
			validator.validate_refresh_token(
				refresh_token, frappe._dict(client_id=other_client.name), request
			)
		)
		self.assertNotIn("user", request)

	def test_patch_hashes_existing_tokens(self):
		access_token = frappe.generate_hash()
		refresh_token = frappe.generate_hash()
		token = make_bearer_token(access_token, refresh_token)

		token_table = frappe.qb.DocType("OAuth Bearer Token")
		(
			frappe.qb.update(token_table)
			.set(token_table.name, access_token)
			.set(token_table.access_token, access_token)
			.set(token_table.refresh_token, refresh_token)
			.where(token_table.name == token.name)
		).run()

		hash_existing_tokens()

		stored_token = frappe.get_doc("OAuth Bearer Token", {"access_token": sha256_hash(access_token)})
		self.assertNotIn(stored_token.name, (access_token, sha256_hash(access_token)))
		self.assertEqual(stored_token.access_token, sha256_hash(access_token))
		self.assertEqual(stored_token.refresh_token, sha256_hash(refresh_token))
		self.assertFalse(frappe.db.exists("OAuth Bearer Token", access_token))

		name_after_first_run = stored_token.name
		hash_existing_tokens()
		stored_token.reload()

		self.assertEqual(stored_token.name, name_after_first_run)
		self.assertEqual(stored_token.access_token, sha256_hash(access_token))
		self.assertEqual(stored_token.refresh_token, sha256_hash(refresh_token))

	def test_refresh_grant_revokes_the_rotated_token(self):
		from frappe.oauth import OAuthWebRequestValidator

		old_refresh_token = frappe.generate_hash()
		old_token = make_bearer_token(frappe.generate_hash(), old_refresh_token)

		new_access_token = frappe.generate_hash()
		new_refresh_token = frappe.generate_hash()
		request = frappe._dict(
			client={"name": old_token.client},
			user=None,
			scopes=["all", "openid"],
			body={"refresh_token": old_refresh_token},
		)
		OAuthWebRequestValidator().save_bearer_token(
			{
				"access_token": new_access_token,
				"refresh_token": new_refresh_token,
				"expires_in": 3600,
			},
			request,
		)

		# The rotated token is revoked, the freshly issued one is active and
		# inherits the user from the token it replaced.
		self.assertEqual(frappe.db.get_value("OAuth Bearer Token", old_token.name, "status"), "Revoked")
		new_token = frappe.get_doc("OAuth Bearer Token", {"access_token": sha256_hash(new_access_token)})
		self.assertEqual(new_token.status, "Active")
		self.assertEqual(new_token.user, "Administrator")

	def test_patch_normalizes_missing_refresh_tokens_to_null(self):
		null_token = make_bearer_token(frappe.generate_hash(), frappe.generate_hash())
		empty_token = make_bearer_token(frappe.generate_hash(), frappe.generate_hash())
		token_table = frappe.qb.DocType("OAuth Bearer Token")
		(
			frappe.qb.update(token_table)
			.set(token_table.refresh_token, None)
			.where(token_table.name == null_token.name)
		).run()
		(
			frappe.qb.update(token_table)
			.set(token_table.refresh_token, "")
			.where(token_table.name == empty_token.name)
		).run()

		hash_existing_tokens()

		self.assertIsNone(frappe.db.get_value("OAuth Bearer Token", null_token.name, "refresh_token"))
		self.assertIsNone(frappe.db.get_value("OAuth Bearer Token", empty_token.name, "refresh_token"))

	def test_empty_access_token_is_not_valid(self):
		from frappe.oauth import OAuthWebRequestValidator

		token = make_bearer_token(frappe.generate_hash(), None, make_oauth_client().name)
		token.db_set("access_token", None)

		for empty_token in ("", None):
			self.assertFalse(
				OAuthWebRequestValidator().validate_bearer_token(empty_token, [], frappe._dict())
			)


def make_bearer_token(access_token: str, refresh_token: str | None, client: str | None = None):
	return frappe.get_doc(
		{
			"doctype": "OAuth Bearer Token",
			"access_token": access_token,
			"refresh_token": refresh_token,
			"expires_in": 3600,
			"scopes": "all openid",
			"status": "Active",
			"user": "Administrator",
			"client": client,
		}
	).insert(ignore_permissions=True)


def make_oauth_client():
	return frappe.get_doc(
		{
			"doctype": "OAuth Client",
			"app_name": frappe.generate_hash(length=10),
			"scopes": "all openid",
			"default_redirect_uri": "http://localhost/callback",
		}
	).insert(ignore_permissions=True)
