# Copyright (c) 2015, Frappe Technologies and Contributors
# License: MIT. See LICENSE
import frappe
from frappe.integrations.utils import OAuth2DynamicClientMetadata, create_new_oauth_client
from frappe.oauth import OAuthWebRequestValidator
from frappe.tests import IntegrationTestCase


class TestOAuthClient(IntegrationTestCase):
	def test_dynamic_client_accepts_each_registered_redirect_uri(self):
		redirect_uris = ["https://example.com/oauth/callback", "https://example.org/oauth/callback"]
		client = create_new_oauth_client(
			OAuth2DynamicClientMetadata(client_name="Test Dynamic Client", redirect_uris=redirect_uris)
		)
		validator = OAuthWebRequestValidator()

		for redirect_uri in redirect_uris:
			self.assertTrue(validator.validate_redirect_uri(client.client_id, redirect_uri, None))
		self.assertFalse(validator.validate_redirect_uri(client.client_id, "https://example.net/", None))
