# Copyright (c) 2015, Frappe Technologies Pvt. Ltd. and Contributors
# License: MIT. See LICENSE

import frappe
from frappe.core.doctype.user_permission.test_user_permission import create_user
from frappe.desk.form.linked_with import get_linked_docs, get_linked_doctypes
from frappe.desk.form.utils import _sort_field_fallback, add_comment, get_next
from frappe.tests import IntegrationTestCase
from frappe.tests.test_model_utils import set_user
from frappe.utils import get_user_by_email


class TestForm(IntegrationTestCase):
	def test_linked_with(self):
		results = get_linked_docs("Role", "System Manager", linkinfo=get_linked_doctypes("Role"))
		self.assertTrue("User" in results)
		self.assertTrue("DocType" in results)

	def test_add_comment_ignores_client_supplied_author(self):
		todo = frappe.get_doc(doctype="ToDo", description="comment author test").insert()
		user = get_user_by_email("test@example.com")
		with set_user(user):
			comment = add_comment(
				"ToDo", todo.name, "spoof attempt", comment_email="Administrator", comment_by="Administrator"
			)

		self.assertEqual(comment.comment_email, "test@example.com")
		self.assertEqual(comment.comment_by, frappe.utils.get_fullname(user))

	def test_savedocs_accepts_native_dict(self):
		from frappe.desk.form.save import savedocs

		frappe.local.form_dict = frappe._dict()
		# doc as a native dict instead of a JSON string (frappe.parse_json passthrough, L18)
		savedocs(doc={"doctype": "ToDo", "description": "via dict"}, action="Save")
		self.assertTrue(frappe.local.response.docs)
		self.assertEqual(frappe.local.response.docs[0].description, "via dict")
		frappe.delete_doc("ToDo", frappe.local.response.docs[0].name)

	def test_savedocs_cancel_keeps_stored_values(self):
		from frappe.desk.form.save import savedocs

		doc = self.make_submitted_doc()
		savedocs(doc=doc.as_dict() | {"test": "changed"}, action="Cancel")

		doc.reload()
		self.assertEqual((doc.docstatus, doc.test), (2, "original"))

	def test_savedocs_keeps_the_rows_of_other_documents(self):
		from frappe.core.doctype.doctype.test_doctype import new_doctype
		from frappe.desk.form.save import savedocs

		child = new_doctype(istable=1).insert().name
		parent = new_doctype(
			fields=[{"fieldtype": "Table", "options": child, "fieldname": "items"}],
			permissions=[{"role": "_Test Role", "read": 1, "write": 1, "create": 1, "if_owner": 1}],
		).insert()
		self.addCleanup(parent.delete, force=True)
		user = create_user("test_form_child_rows@example.com", "_Test Role")
		other = frappe.get_doc({"doctype": parent.name, "items": [{"some_fieldname": "other"}]}).insert()

		with set_user(user.name):
			doc = frappe.get_doc({"doctype": parent.name, "items": [{"some_fieldname": "own"}]}).insert()
			sent = doc.as_dict(convert_dates_to_str=True)
			sent["items"].append({"doctype": child, "name": other.items[0].name, "some_fieldname": "sent"})
			savedocs(sent, "Save")

		self.assertEqual(
			frappe.db.get_value(child, other.items[0].name, ["parent", "some_fieldname"]),
			(other.name, "other"),
		)
		doc.reload()
		self.assertEqual([d.some_fieldname for d in doc.items], ["own", "sent"])

	def test_cancel_ignores_non_workflow_field(self):
		from frappe.desk.form.save import cancel

		doc = self.make_submitted_doc()
		cancel(doc.doctype, doc.name, workflow_state_fieldname="test", workflow_state="changed")

		doc.reload()
		self.assertEqual((doc.docstatus, doc.test), (2, "original"))

	def test_form_response_leaves_the_document_whole(self):
		from frappe.core.doctype.doctype.test_doctype import new_doctype
		from frappe.desk.form.save import send_updated_docs

		doctype = new_doctype(
			fields=[{"fieldtype": "Data", "fieldname": "secret", "label": "Secret", "permlevel": 1}],
			permissions=[{"role": "_Test Role", "read": 1, "write": 1, "create": 1}],
		).insert()
		self.addCleanup(doctype.delete, force=True)
		self.addCleanup(frappe.response.docs.clear)
		user = create_user("test_form_response@example.com", "_Test Role")
		doc = frappe.get_doc(doctype=doctype.name, secret="hidden").insert()

		with set_user(user.name):
			send_updated_docs(doc)
			self.assertIsNone(frappe.response.docs[-1].get("secret"))
			self.assertEqual(doc.secret, "hidden")
			# a job queued before the response saves this same document
			doc.save()

	def make_submitted_doc(self):
		from frappe.automation.doctype.auto_repeat.test_auto_repeat import create_submittable_doctype

		create_submittable_doctype("Test Cancel Scope")
		self.addCleanup(frappe.response.docs.clear)
		doc = frappe.get_doc(doctype="Test Cancel Scope", test="original").insert()
		doc.submit()
		return doc

	def test_sort_field_fallback(self):
		self.assertIsNone(_sort_field_fallback("Note", "name"))
		self.assertIsNone(_sort_field_fallback("Note", "creation"))
		self.assertIsNone(_sort_field_fallback("Note", "public"))
		self.assertEqual(_sort_field_fallback("Note", "expire_notification_on"), "0001-01-01")
		self.assertEqual(_sort_field_fallback("Event Notifications", "time"), "00:00:00")
		self.assertEqual(_sort_field_fallback("Note", "title"), "")
		self.assertEqual(_sort_field_fallback("Note", "nonexistent_field_xyz"), "")

	def test_get_next_with_null_sort_field(self):
		notes = []
		for i, expire in enumerate([None, "2099-01-01", None]):
			note = frappe.get_doc(
				{
					"doctype": "Note",
					"title": f"test_navigate_null_{frappe.generate_hash(length=8)}_{i}",
					"expire_notification_on": expire,
				}
			).insert(ignore_permissions=True)
			notes.append(note.name)

		try:
			filters = {"name": ["in", notes]}

			next_name = get_next(
				"Note",
				notes[0],
				prev=0,
				sort_field="expire_notification_on",
				sort_order="asc",
				filters=filters,
			)
			self.assertIsNotNone(next_name)
			self.assertIn(next_name, notes)

			prev_name = get_next(
				"Note",
				notes[1],
				prev=1,
				sort_field="expire_notification_on",
				sort_order="asc",
				filters=filters,
			)
			self.assertIsNotNone(prev_name)
			self.assertIn(prev_name, [notes[0], notes[2]])
		finally:
			for name in notes:
				frappe.delete_doc("Note", name, force=1, ignore_permissions=True)

	def test_get_next_needs_read_on_the_current_document(self):
		user = create_user("get-next@example.com", "Desk User")
		hidden = frappe.get_doc(
			doctype="Event", subject="Hidden", event_type="Private", starts_on="2026-01-01 10:00:00"
		).insert()

		with set_user(user.name):
			first, second = (
				frappe.get_doc(
					doctype="Event", subject=subject, event_type="Private", starts_on="2026-01-01 10:00:00"
				).insert()
				for subject in ("A", "B")
			)
			filters = {"name": ["in", [first.name, second.name]]}

			self.assertEqual(
				get_next(
					"Event", first.name, prev=0, sort_field="subject", sort_order="asc", filters=filters
				),
				second.name,
			)
			with self.assertRaises(frappe.PermissionError):
				get_next(
					"Event", hidden.name, prev=0, sort_field="subject", sort_order="asc", filters=filters
				)
			with self.assertRaises(frappe.PermissionError):
				get_next("Event", first.name, prev=0, sort_field="not_a_column", filters=filters)
