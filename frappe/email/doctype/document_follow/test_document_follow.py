# Copyright (c) 2019, Frappe Technologies and Contributors
# License: MIT. See LICENSE
from dataclasses import dataclass

import frappe
import frappe.desk.form.document_follow as document_follow
from frappe.desk.form.assign_to import add
from frappe.desk.form.document_follow import get_document_followed_by_user
from frappe.desk.form.utils import add_comment
from frappe.desk.like import toggle_like
from frappe.query_builder import DocType
from frappe.query_builder.functions import Cast_
from frappe.share import add as share
from frappe.tests import IntegrationTestCase
from frappe.tests.utils import delete_committed_docs, delete_docs_if_committed, drop_test_doctypes
from frappe.utils import get_user_by_email


class TestDocumentFollow(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		setup_restricted_role()
		setup_restricted_doctype()
		# creating a DocType commits on MariaDB, and the role with it
		cls.addClassCleanup(delete_docs_if_committed, "Role", "Test Follow Role")
		cls.addClassCleanup(drop_test_doctypes, "Test Document Follow")

	def test_document_follow_version(self):
		user = get_user()
		event_doc = get_event()
		self.addCleanup(delete_committed_follow_mail, user, event_doc.name)

		event_doc.description = "This is a test description for sending mail"
		event_doc.save(ignore_version=False)

		document_follow._unfollow_document("Event", event_doc.name, user.name)
		doc = document_follow._follow_document("Event", event_doc.name, user.name)
		self.assertEqual(doc.user, user.name)

		document_follow.send_hourly_updates()
		emails = get_emails(event_doc, "%This is a test description for sending mail%")
		self.assertIsNotNone(emails)

	def test_document_follow_comment(self):
		user = get_user()
		event_doc = get_event()
		self.addCleanup(delete_committed_follow_mail, user, event_doc.name)

		add_comment(
			event_doc.doctype, event_doc.name, "This is a test comment", "Administrator@example.com", "Bosh"
		)

		document_follow._unfollow_document("Event", event_doc.name, user.name)
		doc = document_follow._follow_document("Event", event_doc.name, user.name)
		self.assertEqual(doc.user, user.name)

		document_follow.send_hourly_updates()
		emails = get_emails(event_doc, "%This is a test comment%")
		self.assertIsNotNone(emails)

	def test_follow_limit(self):
		user = get_user()
		for _ in range(25):
			event_doc = get_event()
			document_follow._unfollow_document("Event", event_doc.name, user.name)
			doc = document_follow._follow_document("Event", event_doc.name, user.name)
			self.assertEqual(doc.user, user.name)
		self.assertEqual(len(get_document_followed_by_user(user.name)), 20)

	def test_follow_on_create(self):
		user = get_user(DocumentFollowConditions(1))
		frappe.set_user(user.name)
		event = get_event()

		event.description = "This is a test description for sending mail"
		event.save(ignore_version=False)

		documents_followed = get_events_followed_by_user(event.name, user.name)
		self.assertTrue(documents_followed)

	def test_do_not_follow_on_create(self):
		user = get_user()
		frappe.set_user(user.name)

		event = get_event()

		documents_followed = get_events_followed_by_user(event.name, user.name)
		self.assertFalse(documents_followed)

	def test_do_not_follow_on_update(self):
		user = get_user()
		frappe.set_user(user.name)
		event = get_event()

		event.description = "This is a test description for sending mail"
		event.save(ignore_version=False)

		documents_followed = get_events_followed_by_user(event.name, user.name)
		self.assertFalse(documents_followed)

	def test_follow_on_comment(self):
		user = get_user(DocumentFollowConditions(0, 1))
		frappe.set_user(user.name)
		event = get_event()

		add_comment(event.doctype, event.name, "This is a test comment", "Administrator@example.com", "Bosh")

		documents_followed = get_events_followed_by_user(event.name, user.name)
		self.assertTrue(documents_followed)

	def test_do_not_follow_on_comment(self):
		user = get_user()
		frappe.set_user(user.name)
		event = get_event()

		add_comment(event.doctype, event.name, "This is a test comment", "Administrator@example.com", "Bosh")

		documents_followed = get_events_followed_by_user(event.name, user.name)
		self.assertFalse(documents_followed)

	def test_follow_on_like(self):
		user = get_user(DocumentFollowConditions(0, 0, 1))
		frappe.set_user(user.name)
		event = get_event()

		toggle_like(event.doctype, event.name, add="Yes")

		documents_followed = get_events_followed_by_user(event.name, user.name)
		self.assertTrue(documents_followed)

	def test_do_not_follow_on_like(self):
		user = get_user()
		frappe.set_user(user.name)
		event = get_event()

		toggle_like(event.doctype, event.name)

		documents_followed = get_events_followed_by_user(event.name, user.name)
		self.assertFalse(documents_followed)

	def test_follow_on_assign(self):
		user = get_user(DocumentFollowConditions(0, 0, 0, 1))
		event = get_event()

		add({"assign_to": [user.name], "doctype": event.doctype, "name": event.name})

		documents_followed = get_events_followed_by_user(event.name, user.name)
		self.assertTrue(documents_followed)

	def test_follow_on_assign_from_low_permission_session(self):
		assignee = get_user(DocumentFollowConditions(0, 0, 0, 1))
		event = get_event()

		web_user = get_web_user()
		frappe.set_user(web_user.name)

		from frappe.desk.form.assign_to import _add

		_add(
			{"assign_to": [assignee.name], "doctype": event.doctype, "name": event.name},
			ignore_permissions=True,
		)

		frappe.set_user("Administrator")
		self.assertTrue(get_events_followed_by_user(event.name, assignee.name))

	def test_do_not_follow_on_assign(self):
		user = get_user()
		frappe.set_user(user.name)
		event = get_event()

		add({"assign_to": [user.name], "doctype": event.doctype, "name": event.name})

		documents_followed = get_events_followed_by_user(event.name, user.name)
		self.assertFalse(documents_followed)

	def test_follow_on_share(self):
		user = get_user(DocumentFollowConditions(0, 0, 0, 0, 1))
		event = get_event()

		share(user=user.name, doctype=event.doctype, name=event.name)

		documents_followed = get_events_followed_by_user(event.name, user.name)
		self.assertTrue(documents_followed)

	def test_do_not_follow_on_share(self):
		user = get_user()
		event = get_event()

		share(user=user.name, doctype=event.doctype, name=event.name)

		documents_followed = get_events_followed_by_user(event.name, user.name)
		self.assertFalse(documents_followed)

	def test_unfollow_accepts_autoincrement_name(self):
		self.assertFalse(document_follow.unfollow_document("ToDo", 0))

	def test_cannot_follow_without_read_permission(self):
		user = get_user()
		event_doc = get_event()
		frappe.share.remove("Event", event_doc.name, user.name)

		frappe.set_user(user.name)
		result = document_follow._follow_document("Event", event_doc.name, user.name)
		self.assertFalse(result)
		frappe.set_user("Administrator")

	def test_revoked_access_cleans_up_follow(self):
		user = get_user()
		event_doc = get_event()
		document_follow._follow_document("Event", event_doc.name, user.name)

		self.assertTrue(
			frappe.db.exists(
				"Document Follow", {"ref_doctype": "Event", "ref_docname": event_doc.name, "user": user.name}
			)
		)

		frappe.share.remove("Event", event_doc.name, user.name)

		message, valid_follows = document_follow.get_message_for_user("Hourly", user.name)

		self.assertFalse(
			frappe.db.exists(
				"Document Follow", {"ref_doctype": "Event", "ref_docname": event_doc.name, "user": user.name}
			)
		)
		self.assertEqual(message, [])
		self.assertEqual(valid_follows, [])

	def test_field_changed_respects_permlevel(self):
		"""get_field_changed must include permlevel-0 fields and exclude permlevel-1 fields."""
		user = get_user()
		user.remove_roles("System Manager")
		user.add_roles("Test Follow Role")

		v = frappe._dict(modified=frappe.utils.now_datetime(), modified_by="Administrator")
		changed = [
			["public_field", "old", "new"],  # permlevel 0 — must pass
			["secret_field", "old", "new"],  # permlevel 1 — must be blocked
		]

		from frappe.desk.form.document_follow import get_field_changed

		result = get_field_changed(changed, "10:00 AM", "Test Document Follow", "test-doc", v, user.name)

		fields = [r["data"]["field"] for r in result]
		self.assertIn("public_field", fields)
		self.assertNotIn("secret_field", fields)

	def test_added_row_respects_permlevel(self):
		"""get_added_row must include permlevel-0 table fields and exclude permlevel-1 ones."""
		user = get_user()
		user.remove_roles("System Manager")
		user.add_roles("Test Follow Role")

		v = frappe._dict(modified=frappe.utils.now_datetime(), modified_by="Administrator")
		added = [
			["child_table", {"role": "test"}],  # permlevel 0 — must pass
			["restricted_table", {"role": "test"}],  # permlevel 1 — must be blocked
		]

		from frappe.desk.form.document_follow import get_added_row

		result = get_added_row(added, "10:00 AM", "Test Document Follow", "test-doc", v, user.name)

		table_fields = [r["data"]["to"] for r in result]
		self.assertIn("child_table", table_fields)
		self.assertNotIn("restricted_table", table_fields)

	def test_row_changed_respects_permlevel(self):
		"""get_row_changed must include permlevel-0 child table changes and exclude permlevel-1 ones."""
		user = get_user()
		user.remove_roles("System Manager")
		user.add_roles("Test Follow Role")

		v = frappe._dict(modified=frappe.utils.now_datetime(), modified_by="Administrator")
		row_changed = [
			["child_table", "row-1", None, [["role", "old_role", "new_role"]]],  # permlevel 0 — must pass
			[
				"restricted_table",
				"row-2",
				None,
				[["role", "old_role", "new_role"]],
			],  # permlevel 1 — must be blocked
		]

		from frappe.desk.form.document_follow import get_row_changed

		result = get_row_changed(row_changed, "10:00 AM", "Test Document Follow", "test-doc", v, user.name)

		table_fields = [r["data"]["table_field"] for r in result]
		self.assertIn("child_table", table_fields)
		self.assertNotIn("restricted_table", table_fields)


def delete_committed_follow_mail(user, event):
	"""Delete what a test committed when `send_hourly_updates` committed the mail it queued."""
	frappe.db.rollback()
	queues = {
		*frappe.get_all("Email Queue Recipient", {"recipient": user.email}, pluck="parent"),
		*frappe.get_all("Email Queue", {"reference_name": ("in", [user.name, event])}, pluck="name"),
	}
	if queues:
		frappe.db.delete("Email Queue Recipient", {"parent": ("in", list(queues))})
		frappe.db.delete("Email Queue", {"name": ("in", list(queues))})
	frappe.db.delete("Document Follow", {"user": user.name})
	frappe.db.delete("Version", {"ref_doctype": "Event", "docname": event})
	frappe.db.delete("Comment", {"reference_doctype": "Event", "reference_name": event})
	# deleting the Event as a document would write the user's Event settings to the database
	frappe.db.delete("Event", event)
	frappe.db.commit()  # the test committed these rows; nosemgrep
	delete_committed_docs("User", user.name)


def get_events_followed_by_user(event_name, user_name):
	DocumentFollow = DocType("Document Follow")
	return (
		frappe.qb.from_(DocumentFollow)
		.where(DocumentFollow.ref_doctype == "Event")
		.where(DocumentFollow.ref_docname == event_name)
		.where(DocumentFollow.user == user_name)
		.select(DocumentFollow.name)
	).run()


def get_event():
	doc = frappe.get_doc(
		{
			"doctype": "Event",
			"subject": "_Test_Doc_Follow",
			"doc.starts_on": frappe.utils.now(),
			"doc.ends_on": frappe.utils.add_days(frappe.utils.now(), 5),
			"doc.description": "Hello",
		}
	)
	doc.insert()
	frappe.share.add("Event", doc.name, get_user_by_email("test@docsub.com"), read=1)
	return doc


def get_user(document_follow=None):
	frappe.set_user("Administrator")
	if user := get_user_by_email("test@docsub.com"):
		frappe.delete_doc("User", user)
	doc = frappe.new_doc("User")
	doc.email = "test@docsub.com"
	doc.first_name = "Test"
	doc.last_name = "User"
	doc.send_welcome_email = 0
	doc.document_follow_notify = 1
	doc.document_follow_frequency = "Hourly"
	doc.__dict__.update(document_follow.__dict__ if document_follow else {})
	doc.insert()
	doc.add_roles("System Manager")
	return doc


def get_web_user():
	frappe.set_user("Administrator")
	if user := get_user_by_email("webuser@docsub.com"):
		frappe.delete_doc("User", user)
	doc = frappe.new_doc("User")
	doc.email = "webuser@docsub.com"
	doc.first_name = "Web"
	doc.user_type = "Website User"
	doc.send_welcome_email = 0
	doc.insert()
	return doc


def get_emails(event_doc, search_string):
	EmailQueue = DocType("Email Queue")
	EmailQueueRecipient = DocType("Email Queue Recipient")

	return (
		frappe.qb.from_(EmailQueue)
		.join(EmailQueueRecipient)
		.on(EmailQueueRecipient.parent == Cast_(EmailQueue.name, "varchar"))
		.where(
			EmailQueueRecipient.recipient == "test@docsub.com",
		)
		.where(EmailQueue.message.like(f"%{event_doc.doctype}%"))
		.where(EmailQueue.message.like(f"%{event_doc.name}%"))
		.where(EmailQueue.message.like(search_string))
		.select(EmailQueue.message)
		.limit(1)
	).run()


def setup_restricted_doctype():
	"""Create a test doctype with fields at permlevel 0 and 1."""
	if frappe.db.exists("DocType", "Test Document Follow"):
		return

	frappe.get_doc(
		{
			"doctype": "DocType",
			"name": "Test Document Follow",
			"module": "Core",
			"custom": 1,
			"track_changes": 1,
			"fields": [
				{
					"fieldname": "public_field",
					"fieldtype": "Data",
					"label": "Public Field",
					"permlevel": 0,
				},
				{
					"fieldname": "secret_field",
					"fieldtype": "Data",
					"label": "Secret Field",
					"permlevel": 1,
				},
				{
					"fieldname": "child_table",
					"fieldtype": "Table",
					"label": "Child Table",
					"options": "Has Role",
					"permlevel": 0,
				},
				{
					"fieldname": "restricted_table",
					"fieldtype": "Table",
					"label": "Restricted Table",
					"options": "Has Role",
					"permlevel": 1,
				},
			],
			"permissions": [
				{
					"role": "Test Follow Role",
					"permlevel": 0,
					"read": 1,
				},
			],
		}
	).insert(ignore_permissions=True)


def setup_restricted_role():
	"""Create a role with only permlevel-0 read on the test doctype."""
	if not frappe.db.exists("Role", "Test Follow Role"):
		frappe.get_doc({"doctype": "Role", "role_name": "Test Follow Role"}).insert()


@dataclass
class DocumentFollowConditions:
	follow_created_documents: int = 0
	follow_commented_documents: int = 0
	follow_liked_documents: int = 0
	follow_assigned_documents: int = 0
	follow_shared_documents: int = 0
