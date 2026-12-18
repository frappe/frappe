# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and Contributors
# License: MIT. See LICENSE

from unittest.mock import patch

import frappe
from frappe.integrations.doctype.google_calendar.google_calendar import google_callback
from frappe.integrations.google_oauth import create_google_oauth_state
from frappe.tests import IntegrationTestCase
from frappe.utils import set_request


class TestGoogleCalendar(IntegrationTestCase):
	def test_callback_accepts_code_only_for_own_authorization(self):
		calendar = frappe.new_doc("Google Calendar", calendar_name="_Test Callback", user="Administrator")
		calendar.db_insert()
		set_request(method="GET")
		token = {"refresh_token": "new-refresh-token"}
		other_state = create_google_oauth_state({"g_calendar": calendar.name, "user": "Guest"})
		own_state = create_google_oauth_state({"g_calendar": calendar.name, "user": "Administrator"})

		with (
			patch.object(frappe.db, "commit"),
			patch("requests.post", **{"return_value.json.return_value": token}) as post,
		):
			google_callback(code="no-state")
			google_callback(code="other-user", state=other_state)
			self.assertIsNone(frappe.db.get_value("Google Calendar", calendar.name, "authorization_code"))
			post.assert_not_called()

			google_callback(code="own", state=own_state)
			self.assertEqual(
				frappe.db.get_value("Google Calendar", calendar.name, "authorization_code"), "own"
			)
			post.assert_called_once()
