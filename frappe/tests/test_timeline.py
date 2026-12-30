# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and Contributors
# License: MIT. See LICENSE
from unittest.mock import patch

import frappe
from frappe.desk.doctype.todo.todo import ToDo
from frappe.desk.form.activity import (
	activity_text,
	get_activity_timeline,
	parse_email_attachments,
	parse_visible_types,
	readable_permlevels,
)
from frappe.tests import IntegrationTestCase
from frappe.tests.utils import FrappeTestCase


class TestActivityText(FrappeTestCase):
	def test_html_entities_are_decoded(self):
		self.assertEqual(
			activity_text("added tag Released &amp; removed tag Pending Release"),
			"added tag Released & removed tag Pending Release",
		)


class TestParseVisibleTypes(FrappeTestCase):
	def test_empty_means_no_filter(self):
		self.assertEqual(parse_visible_types(None), (None, None))
		self.assertEqual(parse_visible_types([]), (None, None))

	def test_types_and_version_fields(self):
		types, fields = parse_visible_types(["email", "comment", {"version": ["status", "priority"]}])
		self.assertEqual(types, {"email", "comment", "version"})
		self.assertEqual(fields, ["status", "priority"])

	def test_json_string_is_parsed(self):
		# form/query transport delivers arguments as JSON strings
		types, fields = parse_visible_types('["email", {"version": ["status"]}]')
		self.assertEqual(types, {"email", "version"})
		self.assertEqual(fields, ["status"])

	def test_unknown_names_are_left_alone(self):
		# unknown types/fields simply match nothing, like an unknown column in get_list
		types, fields = parse_visible_types(["nope", {"version": ["not_a_field", 5]}])
		self.assertEqual(types, {"nope", "version"})
		self.assertEqual(fields, ["not_a_field", 5])

	def test_malformed_shapes_are_rejected(self):
		for bad in (
			"not json",  # transport string must decode
			[{"version": "status"}],  # field list must be a list
			[1],  # entries are strings or maps
			[42, True],
			{"version": ["status"]},  # top level must be a list
		):
			with self.assertRaises(frappe.ValidationError):
				parse_visible_types(bad)


class TestReadablePermlevels(FrappeTestCase):
	def test_permlevel_zero_readable_with_permission_rows(self):
		levels = readable_permlevels(frappe.get_meta("User"))
		self.assertIsNotNone(levels)
		self.assertIn(0, levels)

	def test_no_permission_rows_means_unrestricted(self):
		# child doctypes carry no permission rows of their own
		self.assertIsNone(readable_permlevels(frappe.get_meta("DocField")))


def call_log(doc):
	return [
		{
			"type": "call",
			"key": f"call:{doc.name}",
			"timestamp": "2000-01-01 00:00:00",
			"author": {"email": "Administrator", "fullname": "Administrator", "image": None},
			"data": {"name": doc.name, "duration": 60},
		}
	]


class TestControllerActivities(IntegrationTestCase):
	def setUp(self):
		self.todo = frappe.get_doc(doctype="ToDo", description="timeline test").insert()

	def activities(self, visible_types=None):
		return get_activity_timeline("ToDo", self.todo.name, visible_types)["activities"]

	def test_a_controller_without_the_method_adds_nothing(self):
		self.assertFalse(hasattr(ToDo, "get_additional_activities"))
		self.assertEqual({a["type"] for a in self.activities()}, {"log"})

	def test_a_method_that_returns_none_adds_nothing(self):
		expected = self.activities()
		with patch.object(ToDo, "get_additional_activities", lambda doc: None, create=True):
			self.assertEqual(self.activities(), expected)

	def test_controller_rows_join_the_timeline_in_order(self):
		with patch.object(ToDo, "get_additional_activities", call_log, create=True):
			activities = self.activities()

		self.assertEqual(activities[0], call_log(self.todo)[0])
		self.assertEqual(activities[1]["key"], "creation")

	def test_visible_types_filter_controller_rows(self):
		with patch.object(ToDo, "get_additional_activities", call_log, create=True):
			self.assertEqual([a["type"] for a in self.activities(["call"])], ["call"])
			self.assertNotIn("call", {a["type"] for a in self.activities(["log"])})

	def test_a_row_with_a_key_frappe_returned_is_dropped(self):
		creation = self.activities()[0]
		clash = {**creation, "data": {"name": "creation", "subtype": "created", "text": "clash"}}

		with patch.object(ToDo, "get_additional_activities", lambda doc: [clash], create=True):
			activities = self.activities()

		self.assertEqual([a for a in activities if a["key"] == "creation"], [creation])


class TestTagLogActivities(IntegrationTestCase):
	def test_tag_comments_become_tag_log_rows(self):
		todo = frappe.get_doc(doctype="ToDo", description="tag timeline test").insert()
		todo.add_comment("Tag", "_Test Timeline Tag")
		todo.add_comment("Tag Removed", "_Test Deleted Tag")
		todo.add_comment("Tag", "_Test R&D")

		rows = get_activity_timeline("ToDo", todo.name, ["tag_log"])["activities"]

		self.assertCountEqual(
			[(r["data"]["action"], r["data"]["tag"]) for r in rows],
			[
				("added", "_Test Timeline Tag"),
				("removed", "_Test Deleted Tag"),
				("added", "_Test R&D"),
			],
		)
		self.assertTrue(all(r["key"] == f"tag_log:{r['data']['name']}" for r in rows))
		self.assertNotIn(
			"tag_log", {a["type"] for a in get_activity_timeline("ToDo", todo.name, ["log"])["activities"]}
		)


class TestEmailAttachments(FrappeTestCase):
	def test_name_and_size_pass_through(self):
		parsed = parse_email_attachments(
			[{"file_url": "/files/a.pdf", "file_name": "Quote.pdf", "file_size": 2048, "is_private": 1}]
		)
		self.assertEqual(
			parsed,
			[{"file_url": "/files/a.pdf", "file_name": "Quote.pdf", "file_size": 2048, "is_private": 1}],
		)

	def test_name_from_url_and_no_size_for_an_older_shape(self):
		parsed = parse_email_attachments('[{"file_url": "/private/files/b.png", "is_private": 1}]')
		self.assertEqual(parsed[0]["file_name"], "b.png")
		self.assertIsNone(parsed[0]["file_size"])


class TestEmailActivityAttachments(IntegrationTestCase):
	def test_email_rows_carry_direction_and_files(self):
		user = "timeline.attachments@example.com"
		if not frappe.db.exists("User", user):
			frappe.get_doc(doctype="User", email=user, first_name="Timeline", send_welcome_email=0).insert(
				ignore_permissions=True
			)
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user(user)
		todo = frappe.get_doc(doctype="ToDo", description="email attachment test").insert()
		communication = frappe.get_doc(
			doctype="Communication",
			communication_type="Communication",
			communication_medium="Email",
			sent_or_received="Received",
			subject="Quote",
			sender="customer@example.com",
			reference_doctype="ToDo",
			reference_name=todo.name,
		).insert(ignore_permissions=True)
		frappe.get_doc(
			doctype="File",
			file_name="quote.txt",
			content=b"hello",
			attached_to_doctype="Communication",
			attached_to_name=communication.name,
		).insert(ignore_permissions=True)

		row = get_activity_timeline("ToDo", todo.name, ["email"])["activities"][0]

		self.assertEqual(row["data"]["sentOrReceived"], "Received")
		attachment = row["data"]["attachments"][0]
		self.assertEqual(attachment["file_name"], "quote.txt")
		self.assertEqual(attachment["file_size"], 5)
