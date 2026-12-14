# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and Contributors
# License: MIT. See LICENSE

from contextlib import contextmanager

import frappe
from frappe.core.doctype.doctype.test_doctype import new_doctype
from frappe.database.database import savepoint
from frappe.desk.gantt import (
	get_calendar,
	get_date_changes,
	get_logged_dates,
	get_moves,
	get_titles,
	record_saves,
	save_dates,
	undo_moves,
)
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, getdate


class TestGantt(IntegrationTestCase):
	def test_undo_puts_back_every_moved_document(self):
		with self.linked_todos() as todos:
			result = save_dates("ToDo", todos[0], {"date": "2026-01-14"}, ["date"])
			self.assertEqual([move["name"] for move in result["moves"]], todos)
			self.assertEqual(get_dates(todos), ["2026-01-14", "2026-01-15", "2026-01-16"])
			self.assertFalse(result["hidden"] or result["others"])

			undo_moves("ToDo", frappe.as_json(result["moves"]), ["date"])
			self.assertEqual(get_dates(todos), ["2026-01-12", "2026-01-12", "2026-01-12"])

	def test_undo_is_refused_when_it_is_not_safe(self):
		with self.linked_todos() as todos:
			result = save_dates("ToDo", todos[0], {"date": "2026-01-14"}, ["date"])
			frappe.db.set_value("ToDo", todos[2], "date", "2026-02-01")
			with self.assertRaisesRegex(frappe.ValidationError, "changed after the move"):
				undo_moves("ToDo", frappe.as_json(result["moves"]), ["date"])
			self.assertEqual(get_dates(todos), ["2026-01-14", "2026-01-15", "2026-02-01"])

			# only the first one moves, and Undo would push the second
			frappe.db.set_value("ToDo", todos[1], "date", "2026-03-01")
			result = save_dates("ToDo", todos[0], {"date": "2026-01-10"}, ["date"])
			self.assertEqual([move["name"] for move in result["moves"]], todos[:1])
			frappe.db.set_value("ToDo", todos[1], "date", "2026-01-12")
			with self.assertRaisesRegex(frappe.ValidationError, "would also move"):
				undo_moves("ToDo", frappe.as_json(result["moves"]), ["date"])

	def test_undo_is_refused_for_documents_of_others(self):
		other = get_gantt_user("gantt-other@example.com")
		with self.linked_todos() as todos:
			result = save_dates("ToDo", todos[0], {"date": "2026-01-14"}, ["date"])
			with self.set_user(other):
				with self.assertRaisesRegex(frappe.ValidationError, "can't change them"):
					undo_moves("ToDo", frappe.as_json(result["moves"]), ["date"])
			self.assertEqual(get_dates(todos), ["2026-01-14", "2026-01-15", "2026-01-16"])

	def test_failed_insert_does_not_hide_a_change(self):
		tag = frappe.get_doc(doctype="Tag", name="gantt tag").insert()
		with record_saves() as saves:
			with savepoint(catch=frappe.DuplicateEntryError):
				frappe.get_doc(doctype="Tag", name=tag.name).insert()
			self.assertEqual(saves, [])
			tag.description = "changed"
			tag.save()
		self.assertTrue(get_moves("ToDo", saves, ["date"], {})["others"])

	@contextmanager
	def linked_todos(self):
		"""Three ToDos of a normal user, where moving one later pushes the next."""
		with (
			self.patch_hooks({"doc_events": {"ToDo": {"on_update": [f"{__name__}.push_next"]}}}),
			self.set_user(get_gantt_user()),
		):
			frappe.local.doc_events_hooks = None
			try:
				names = []
				for _index in range(3):
					description = f"after {names[-1]}" if names else "first"
					todo = frappe.get_doc(doctype="ToDo", description=description, date="2026-01-12")
					names.append(todo.insert().name)
				yield names
			finally:
				frappe.local.doc_events_hooks = None

	def test_date_changes_of_readable_documents(self):
		user = get_gantt_user()
		mine = frappe.get_doc(
			doctype="ToDo", description="gantt mine", allocated_to=user, date="2026-01-12"
		).insert()
		other = frappe.get_doc(
			doctype="ToDo", description="gantt other", allocated_to="Administrator", date="2026-01-12"
		).insert()
		for todo in (mine, other):
			todo.date = "2026-02-13"
			todo.description += " moved"
			todo.save(ignore_version=False)

		with self.set_user(user):
			result = get_date_changes("ToDo", [mine.name, other.name], ["date", "description"], "2000-01-01")

		self.assertEqual(list(result["changes"]), [mine.name])
		[change] = result["changes"][mine.name]
		self.assertEqual(
			(change["field"], change["old"], change["new"], change["by"]),
			("date", "2026-01-12", "2026-02-13", "Administrator"),
		)
		self.assertEqual(result["added"], [mine.name])

	def test_titles_of_readable_documents(self):
		user = get_gantt_user()
		names = [
			frappe.get_doc(doctype="ToDo", description="gantt", allocated_to=allocated_to).insert().name
			for allocated_to in (user, "Administrator")
		]
		with self.set_user(user):
			self.assertEqual(get_titles("ToDo", names), {names[0]: "gantt"})
			self.assertEqual(get_titles("Error Log", names), {})

	def test_titles_need_more_than_select_access(self):
		user = get_gantt_user()
		permissions = [
			{"role": "Desk User", "read": 1, "if_owner": 1},
			{"role": "All", "select": 1, "read": 0},
		]
		doctype = new_doctype(permissions=permissions, title_field="some_fieldname").insert().name
		mine, other = (
			frappe.get_doc(doctype=doctype, some_fieldname=title).insert() for title in ("Mine", "Other")
		)
		mine.db_set("owner", user)
		with self.set_user(user):
			self.assertEqual(get_titles(doctype, [mine.name, other.name]), {mine.name: "Mine"})

	def test_calendar_merges_every_hook(self):
		hooks = {"gantt_calendar": [f"{__name__}.holidays_calendar", f"{__name__}.leave_calendar"]}
		with self.patch_hooks(hooks), self.set_user(get_gantt_user()):
			calendar = get_calendar(
				"ToDo", "2026-01-01", "2026-01-31", ["test@example.com"], names=["TODO-1"]
			)

		self.assertEqual(list(calendar["holidays"]), ["2026-01-26", "2026-01-04"])
		self.assertEqual(
			calendar["covered"],
			[{"from": "2026-01-01", "to": "2026-01-31"}, {"from": "2026-01-01", "to": "2026-01-15"}],
		)
		self.assertEqual(
			calendar["busy"]["test@example.com"],
			[
				{"from": "2026-01-12", "to": "2026-01-13", "label": "Training"},
				{"from": "2026-01-20", "to": "2026-01-20", "label": "Leave"},
			],
		)
		self.assertEqual(calendar["off"], {"TODO-1": [{"from": "2026-01-03", "to": "2026-01-04"}]})

	def test_logged_dates_are_read_in_the_format_of_who_saved_them(self):
		for language, date_format in (("en-US", "mm-dd-yyyy"), ("en-GB", "dd-mm-yyyy")):
			frappe.db.set_value("Language", language, "date_format", date_format)
			self.addCleanup(frappe.clear_document_cache, "Language", language)
			frappe.clear_document_cache("Language", language)
		saver = get_gantt_user()
		frappe.db.set_value("User", saver, "language", "en-US")
		self.addCleanup(frappe.clear_document_cache, "User", saver)
		frappe.clear_document_cache("User", saver)
		version = frappe._dict(
			owner=saver,
			creation="2026-03-06",
			data=frappe.as_json({"changed": [["date", "03-04-2026", "03-05-2026"]]}),
		)

		with self.set_user(get_gantt_user("gantt-viewer-gb@example.com", "en-GB")):
			[change] = get_logged_dates(version, {"date": "Date"})

		self.assertEqual((change["old"], change["new"]), ("2026-03-04", "2026-03-05"))


def get_gantt_user(email="gantt-viewer@example.com", language=None):
	if user := frappe.db.get_value("User", {"email": email}):
		return user
	return (
		frappe.get_doc(
			doctype="User",
			email=email,
			first_name="Gantt",
			language=language,
			send_welcome_email=0,
			roles=[{"role": "Desk User"}],
		)
		.insert()
		.name
	)


def get_dates(names):
	return [str(frappe.db.get_value("ToDo", name, "date")) for name in names]


def push_next(doc, method=None):
	for name in frappe.get_all("ToDo", {"description": ["like", f"%after {doc.name}%"]}, pluck="name"):
		todo = frappe.get_doc("ToDo", name)
		if getdate(todo.date) <= getdate(doc.date):
			todo.date = add_days(doc.date, 1)
			todo.save()


def holidays_calendar(doctype, from_date, to_date, users, filters, **kwargs):
	return {
		"holidays": {"2026-01-26": {"label": "Republic Day", "weekly_off": 0}},
		"busy": {users[0]: [{"from": "2026-01-12", "to": "2026-01-13", "label": "Training"}]},
	}


def leave_calendar(doctype, from_date, to_date, users, filters, names=None, **kwargs):
	return {
		"off": {name: [{"from": "2026-01-03", "to": "2026-01-04"}] for name in names},
		"holidays": {"2026-01-04": {"label": "Sunday", "weekly_off": 1}},
		"covered": [{"from": "2026-01-01", "to": "2026-01-15"}],
		"busy": {users[0]: [{"from": "2026-01-20", "to": "2026-01-20", "label": "Leave"}]},
	}
