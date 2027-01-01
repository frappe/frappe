# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and Contributors
# License: MIT. See LICENSE

from unittest.mock import MagicMock, patch

import frappe
from frappe.integrations.doctype.google_calendar.google_calendar import (
	GoogleCalendar,
	google_callback,
	sync,
)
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

	def test_saving_a_new_event_again_updates_it_in_google(self):
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("test@example.com")
		calendar = frappe.new_doc(
			"Google Calendar",
			calendar_name="_Test Second Save",
			user=frappe.session.user,
			google_calendar_id="test-calendar",
			push_to_google_calendar=1,
		)
		calendar.db_insert()
		service = MagicMock()
		events = service.events.return_value
		for method in (events.insert, events.get, events.update):
			method.return_value.execute.return_value = {"id": "new-event"}

		with (
			patch.object(GoogleCalendar, "get_access_token", return_value="token"),
			patch("googleapiclient.discovery.build", return_value=service),
		):
			event = frappe.new_doc(
				"Event",
				subject="_Test Second Save",
				starts_on="2026-01-05 10:00:00",
				sync_with_google_calendar=1,
				google_calendar=calendar.name,
			).insert()
			event.save()

		events.insert.assert_called_once()
		self.assertEqual(events.update.call_args.kwargs["eventId"], "new-event")

	def test_first_event_uses_the_calendar_created_for_it(self):
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("test@example.com")
		calendar = frappe.new_doc(
			"Google Calendar",
			calendar_name="_Test First Push",
			user=frappe.session.user,
			push_to_google_calendar=1,
		)
		calendar.db_insert()
		service = MagicMock()
		service.calendars().insert().execute.return_value = {"id": "new-calendar"}
		service.events().insert().execute.return_value = {"id": "new-event"}

		with (
			patch.object(frappe.db, "commit"),
			patch.object(GoogleCalendar, "get_access_token", return_value="token"),
			patch("googleapiclient.discovery.build", return_value=service),
		):
			event = frappe.new_doc(
				"Event",
				subject="_Test First Push",
				starts_on="2026-01-05 10:00:00",
				sync_with_google_calendar=1,
				google_calendar=calendar.name,
			).insert()

		self.assertEqual(service.events().insert.call_args.kwargs["calendarId"], "new-calendar")
		self.assertEqual(frappe.db.get_value("Event", event.name, "google_calendar_id"), "new-calendar")

	def test_scheduled_sync_continues_after_a_calendar_fails(self):
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("test@example.com")
		for calendar_name in ("_Test Working", "_Test Failing"):
			frappe.new_doc(
				"Google Calendar",
				calendar_name=calendar_name,
				user=frappe.session.user,
				refresh_token="token",
			).db_insert()

		def sync_events(g_calendar):
			if g_calendar == "_Test Failing":
				raise frappe.ValidationError
			return f"{g_calendar} synced"

		with (
			self.change_settings("Google Settings", enable=1),
			patch.object(frappe.db, "commit"),
			patch.object(frappe.db, "rollback"),
			patch(f"{sync.__module__}.sync_events_from_google_calendar", sync_events),
		):
			self.assertIn("_Test Working synced", sync())
