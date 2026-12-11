# Copyright (c) 2019, Frappe Technologies and Contributors
# License: MIT. See LICENSE
import frappe
from frappe.core.doctype.user.test_user import test_user
from frappe.core.doctype.user.user import get_system_users
from frappe.desk.doctype.notification_log.notification_log import (
	enqueue_create_notification,
	get_email_header,
	get_notification_logs,
	get_title,
)
from frappe.desk.doctype.notification_type.notification_type import install_notification_types
from frappe.desk.form.assign_to import add as assign_task
from frappe.tests import IntegrationTestCase
from frappe.tests.utils import delete_docs_if_committed, drop_columns
from frappe.utils import get_user_by_email


class TestNotificationLog(IntegrationTestCase):
	def test_assignment(self):
		todo = get_todo()
		user = get_user()

		assign_task(
			{"assign_to": [user], "doctype": "ToDo", "name": todo.name, "description": todo.description}
		)
		log_type = frappe.db.get_value(
			"Notification Log", {"document_type": "ToDo", "document_name": todo.name}, "type"
		)
		self.assertEqual(log_type, "Assignment")

	def test_share(self):
		todo = get_todo()
		user = get_user()

		frappe.share.add("ToDo", todo.name, user, notify=1)
		log_type = frappe.db.get_value(
			"Notification Log", {"document_type": "ToDo", "document_name": todo.name}, "type"
		)
		self.assertEqual(log_type, "Share")

		email = get_last_email_queue()
		content = f"Subject: {frappe.utils.get_fullname(frappe.session.user)} shared a document ToDo"
		self.assertTrue(content in email.message)

	def test_type_link_conversion_alert_still_self_notifies(self):
		"""`type` is now a Link, but an `Alert` must still insert even for the sender."""
		install_notification_types()
		user = get_user()
		enqueue_create_notification(
			[user],
			{"type": "Alert", "subject": "Self alert", "from_user": user, "link": "/app"},
		)
		self.assertTrue(frappe.db.exists("Notification Log", {"for_user": user, "subject": "Self alert"}))

	def test_mention_records_the_comment_it_was_written_in(self):
		"""The notification is about the document, but a reader needs the comment
		to land on the mention itself."""
		install_notification_types()
		todo = get_todo()
		recipient = make_recipient("notify_mention_source@example.com")
		frappe.db.set_value("User", recipient, {"allowed_in_mentions": 1, "user_type": "System User"})

		comment = todo.add_comment("Comment", f'<span class="mention" data-id="{recipient}">@mention</span>')

		log = frappe.db.get_value(
			"Notification Log",
			{"for_user": recipient, "type": "Mention", "document_name": todo.name},
			["document_type", "source_doctype", "source_name"],
			as_dict=True,
		)
		self.assertEqual(log.document_type, "ToDo")
		self.assertEqual(log.source_doctype, "Comment")
		self.assertEqual(log.source_name, comment.name)

	def test_get_email_header_unknown_type_falls_back(self):
		"""A custom type with no header_map entry must not KeyError."""
		doc = frappe._dict(type="Some Custom Type", document_name="X", email_header=None)
		self.assertEqual(get_email_header(doc), get_email_header(frappe._dict(type="", document_name="X")))

	def test_enqueue_create_notification_fans_out(self):
		install_notification_types()
		recipient = make_recipient("notify_fanout@example.com")
		enqueue_create_notification(
			[recipient],
			{"type": "Mention", "subject": "Hello there", "from_user": "Administrator", "link": "/app"},
		)
		self.assertTrue(
			frappe.db.exists(
				"Notification Log", {"for_user": recipient, "subject": "Hello there", "type": "Mention"}
			)
		)

	def test_enqueue_create_notification_accepts_user_ids(self):
		install_notification_types()
		with test_user(roles=[], generated_id=True) as user:
			enqueue_create_notification(
				[user.name],
				{
					"type": "Mention",
					"subject": "Sent by user ID",
					"from_user": "Administrator",
					"link": "/app",
				},
			)

			self.assertTrue(
				frappe.db.exists("Notification Log", {"for_user": user.name, "subject": "Sent by user ID"})
			)

	def test_enqueue_create_notification_skips_guest(self):
		install_notification_types()
		guest_email = frappe.db.get_value("User", "Guest", "email")
		enqueue_create_notification(
			["Guest", guest_email],
			{"type": "Alert", "subject": "Not for Guest", "from_user": "Administrator"},
		)

		self.assertFalse(frappe.db.exists("Notification Log", {"subject": "Not for Guest"}))

	def test_dedupe_on_prevents_duplicate_rows(self):
		install_notification_types()
		recipient = make_recipient("notify_dedupe@example.com")
		for _ in range(2):
			enqueue_create_notification(
				[recipient],
				{
					"type": "Mention",
					"subject": "Dup subject",
					"document_type": "ToDo",
					"document_name": "DEDUP-1",
					"from_user": "Administrator",
				},
				dedupe_on=["type", "document_name"],
			)
		count = frappe.db.count(
			"Notification Log", {"for_user": recipient, "document_name": "DEDUP-1", "type": "Mention"}
		)
		self.assertEqual(count, 1)

	def test_custom_field_passthrough(self):
		"""Unknown extra fields are ignored; a matching Custom Field receives the value."""
		from frappe.custom.doctype.custom_field.custom_field import create_custom_field

		install_notification_types()
		# adding the column commits on MariaDB, and deleting a custom field keeps its column
		self.addCleanup(drop_columns, "Notification Log", "assistance_url")
		self.addCleanup(delete_docs_if_committed, "Custom Field", "Notification Log-assistance_url")
		create_custom_field(
			"Notification Log",
			{"fieldname": "assistance_url", "label": "Assistance URL", "fieldtype": "Data"},
		)

		frappe.clear_cache(doctype="Notification Log")
		recipient = make_recipient("notify_customfield@example.com")
		enqueue_create_notification(
			[recipient],
			{
				"type": "Mention",
				"subject": "With custom field",
				"from_user": "Administrator",
				"link": "/app",
				"assistance_url": "https://docs.example.com/fix",
				"ignored_field": "this is silently dropped",
			},
		)
		name = frappe.db.get_value(
			"Notification Log", {"for_user": recipient, "subject": "With custom field"}
		)
		self.assertEqual(
			frappe.db.get_value("Notification Log", name, "assistance_url"),
			"https://docs.example.com/fix",
		)

	def test_get_title_falls_back_to_docname_when_title_is_empty(self):
		note = frappe.get_doc({"doctype": "Note", "title": "Notification title"}).insert()
		frappe.db.set_value("Note", note.name, "title", None, update_modified=False)
		self.assertEqual(get_title("Note", note.name), note.name)

	def test_app_derived_from_document_type(self):
		"""`app` is filled from the reference document's owning app on insert."""
		install_notification_types()
		recipient = make_recipient("notify_app_derive@example.com")
		enqueue_create_notification(
			[recipient],
			{
				"type": "Mention",
				"subject": "Derived app",
				"document_type": "ToDo",  # owned by frappe
				"document_name": "APP-DERIVE-1",
				"from_user": "Administrator",
			},
		)
		app = frappe.db.get_value(
			"Notification Log", {"for_user": recipient, "subject": "Derived app"}, "app"
		)
		self.assertEqual(app, "frappe")

	def test_app_explicit_not_overwritten(self):
		"""An explicitly supplied `app` is preserved, not re-derived from document_type."""
		install_notification_types()
		recipient = make_recipient("notify_app_explicit@example.com")
		enqueue_create_notification(
			[recipient],
			{
				"type": "Mention",
				"subject": "Explicit app",
				"app": "crm",
				"document_type": "ToDo",  # would derive to frappe, but explicit wins
				"document_name": "APP-EXPLICIT-1",
				"from_user": "Administrator",
			},
		)
		app = frappe.db.get_value(
			"Notification Log", {"for_user": recipient, "subject": "Explicit app"}, "app"
		)
		self.assertEqual(app, "crm")

	def test_app_empty_when_no_document_type(self):
		"""No document_type and no explicit app => global-only (`app` left empty)."""
		install_notification_types()
		recipient = make_recipient("notify_app_none@example.com")
		enqueue_create_notification(
			[recipient],
			{
				"type": "Mention",
				"subject": "No app",
				"from_user": "Administrator",
				"link": "/app",
			},
		)
		app = frappe.db.get_value("Notification Log", {"for_user": recipient, "subject": "No app"}, "app")
		self.assertFalse(app)

	def test_get_notification_logs_returns_only_your_own(self):
		other = get_user()
		frappe.get_doc(
			{"doctype": "Notification Log", "subject": "for someone else", "for_user": other}
		).insert(ignore_permissions=True)
		frappe.get_doc(
			{"doctype": "Notification Log", "subject": "for you", "for_user": "Administrator"}
		).insert(ignore_permissions=True)

		logs = get_notification_logs(limit=100)["notification_logs"]
		self.assertTrue(logs)
		self.assertEqual({log.for_user for log in logs}, {"Administrator"})

	def test_get_notification_logs_as_a_normal_user(self):
		you = make_recipient("notify_you@example.com")
		other = make_recipient("notify_other@example.com")
		for user in (you, other):
			frappe.get_doc(
				{"doctype": "Notification Log", "subject": f"for {user}", "for_user": user}
			).insert(ignore_permissions=True)

		with self.set_user(you):
			logs = get_notification_logs(limit=100)["notification_logs"]

		self.assertEqual([log.subject for log in logs], [f"for {you}"])

	def test_get_notification_logs_by_read_state(self):
		you = make_recipient("notify_read_state@example.com")
		for subject, read in (("old unread", 0), ("newer read", 1)):
			frappe.get_doc(
				{"doctype": "Notification Log", "subject": subject, "for_user": you, "read": read}
			).insert(ignore_permissions=True)

		with self.set_user(you):
			unread = get_notification_logs(limit=1, read=0)["notification_logs"]
			read = get_notification_logs(limit=1, read=1)["notification_logs"]

		# with one shared limit, the newer read log alone would fill it
		self.assertEqual([log.subject for log in unread], ["old unread"])
		self.assertEqual([log.subject for log in read], ["newer read"])


def make_recipient(email: str) -> str:
	if user := get_user_by_email(email):
		return user

	return (
		frappe.get_doc(
			{
				"doctype": "User",
				"email": email,
				"first_name": email.split("@")[0],
				"send_welcome_email": 0,
			}
		)
		.insert(ignore_permissions=True)
		.name
	)


def get_last_email_queue():
	res = frappe.get_all("Email Queue", fields=["message"], order_by="creation desc", limit=1)
	return res[0]


def get_todo():
	if not frappe.get_all("ToDo"):
		return frappe.get_doc({"doctype": "ToDo", "description": "Test for Notification"}).insert()

	res = frappe.get_all("ToDo", limit=1)
	return frappe.get_cached_doc("ToDo", res[0].name)


def get_user():
	return get_system_users(limit=1)[0]
