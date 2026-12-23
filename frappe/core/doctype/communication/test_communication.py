# Copyright (c) 2022, Frappe Technologies Pvt. Ltd. and Contributors
# License: MIT. See LICENSE
import email
import json
import textwrap
from datetime import timedelta
from email.utils import parseaddr
from typing import TYPE_CHECKING

import frappe
from frappe.core.doctype.communication.communication import Communication, get_emails, parse_email
from frappe.core.doctype.communication.email import add_attachments, make, undo_email_send
from frappe.email import relink
from frappe.email.doctype.email_account.email_account import EmailAccount
from frappe.email.doctype.email_queue.email_queue import EmailQueue
from frappe.tests import IntegrationTestCase
from frappe.utils import add_to_date, get_mail_sender, get_url_to_form, get_user_by_email, now_datetime

if TYPE_CHECKING:
	from frappe.contacts.doctype.contact.contact import Contact


class TestCommunication(IntegrationTestCase):
	def test_email(self):
		valid_email_list = [
			"Full Name <full@example.com>",
			'"Full Name with quotes and <weird@chars.com>" <weird@example.com>',
			"Surname, Name <name.surname@domain.com>",
			"Purchase@ABC <purchase@abc.com>",
			"xyz@abc2.com <xyz@abc.com>",
			"Name [something else] <name@domain.com>",
		]

		invalid_email_list = [
			"[invalid!email]",
			"invalid-email",
			"tes2",
			"e",
			"rrrrrrrr",
			"manas",
			"[[[sample]]]",
			"[invalid!email].com",
		]

		for i, x in enumerate(valid_email_list):
			with self.subTest(i=i, x=x):
				self.assertTrue(frappe.utils.parse_addr(x)[1])

		for i, x in enumerate(invalid_email_list):
			with self.subTest(i=i, x=x):
				self.assertFalse(frappe.utils.parse_addr(x)[0])

	def test_name(self):
		valid_email_list = [
			"Full Name <full@example.com>",
			'"Full Name with quotes and <weird@chars.com>" <weird@example.com>',
			"Surname, Name <name.surname@domain.com>",
			"Purchase@ABC <purchase@abc.com>",
			"xyz@abc2.com <xyz@abc.com>",
			"Name [something else] <name@domain.com>",
		]

		invalid_email_list = [
			"[invalid!email]",
			"invalid-email",
			"tes2",
			"e",
			"rrrrrrrr",
			"manas",
			"[[[sample]]]",
			"[invalid!email].com",
		]

		for x in valid_email_list:
			self.assertTrue(frappe.utils.parse_addr(x)[0])

		for x in invalid_email_list:
			self.assertFalse(frappe.utils.parse_addr(x)[0])

	def test_circular_linking(self):
		a = frappe.get_doc(
			{
				"doctype": "Communication",
				"communication_type": "Communication",
				"content": "This was created to test circular linking: Communication A",
			}
		).insert(ignore_permissions=True)

		b = frappe.get_doc(
			{
				"doctype": "Communication",
				"communication_type": "Communication",
				"content": "This was created to test circular linking: Communication B",
				"reference_doctype": "Communication",
				"reference_name": a.name,
			}
		).insert(ignore_permissions=True)

		c = frappe.get_doc(
			{
				"doctype": "Communication",
				"communication_type": "Communication",
				"content": "This was created to test circular linking: Communication C",
				"reference_doctype": "Communication",
				"reference_name": b.name,
			}
		).insert(ignore_permissions=True)

		a = frappe.get_doc("Communication", a.name)
		a.reference_doctype = "Communication"
		a.reference_name = c.name

		self.assertRaises(frappe.CircularLinkingError, a.save)

	def test_deduplication_timeline_links(self):
		frappe.delete_doc_if_exists("Note", "deduplication timeline links")

		note = frappe.get_doc(
			{
				"doctype": "Note",
				"title": "deduplication timeline links",
				"content": "deduplication timeline links",
			}
		).insert(ignore_permissions=True)

		comm = frappe.get_doc(
			{
				"doctype": "Communication",
				"communication_type": "Communication",
				"content": "Deduplication of Links",
				"communication_medium": "Email",
			}
		).insert(ignore_permissions=True)

		# adding same link twice
		comm.add_link(link_doctype="Note", link_name=note.name, autosave=True)
		comm.add_link(link_doctype="Note", link_name=note.name, autosave=True)

		comm = frappe.get_doc("Communication", comm.name)

		self.assertNotEqual(2, len(comm.timeline_links))

	def test_contacts_attached(self):
		contact_sender: Contact = frappe.get_doc(
			{
				"doctype": "Contact",
				"first_name": "contact_sender",
			}
		)
		contact_sender.add_email("comm_sender@example.com")
		contact_sender.insert(ignore_permissions=True)

		contact_recipient: Contact = frappe.get_doc(
			{
				"doctype": "Contact",
				"first_name": "contact_recipient",
			}
		)
		contact_recipient.add_email("comm_recipient@example.com")
		contact_recipient.insert(ignore_permissions=True)

		contact_cc: Contact = frappe.get_doc(
			{
				"doctype": "Contact",
				"first_name": "contact_cc",
			}
		)
		contact_cc.add_email("comm_cc@example.com")
		contact_cc.insert(ignore_permissions=True)

		comm: Communication = frappe.get_doc(
			{
				"doctype": "Communication",
				"communication_medium": "Email",
				"subject": "Contacts Attached Test",
				"sender": "comm_sender@example.com",
				"recipients": "comm_recipient@example.com",
				"cc": "comm_cc@example.com",
			}
		).insert(ignore_permissions=True)

		comm = frappe.get_doc("Communication", comm.name)
		contact_links = [x.link_name for x in comm.timeline_links]

		self.assertIn(contact_sender.name, contact_links)
		self.assertIn(contact_recipient.name, contact_links)
		self.assertIn(contact_cc.name, contact_links)

	def test_relink_updates_comment_count(self):
		"""https://github.com/frappe/frappe/issues/4513"""
		frappe.delete_doc_if_exists("Note", "test relink comment count - old")
		frappe.delete_doc_if_exists("Note", "test relink comment count - new")

		old_note = frappe.get_doc(
			{"doctype": "Note", "title": "test relink comment count - old", "content": "old"}
		).insert(ignore_permissions=True)
		new_note = frappe.get_doc(
			{"doctype": "Note", "title": "test relink comment count - new", "content": "new"}
		).insert(ignore_permissions=True)

		comm = frappe.get_doc(
			{
				"doctype": "Communication",
				"communication_type": "Communication",
				"content": "Test relink comment count",
				"reference_doctype": "Note",
				"reference_name": old_note.name,
			}
		).insert(ignore_permissions=True)

		def comment_count(doctype, name):
			_comments = frappe.db.get_value(doctype, name, "_comments") or "[]"
			return len(json.loads(_comments))

		self.assertEqual(comment_count("Note", old_note.name), 1)
		self.assertEqual(comment_count("Note", new_note.name), 0)

		relink(comm.name, reference_doctype="Note", reference_name=new_note.name)

		self.assertEqual(comment_count("Note", old_note.name), 0)
		self.assertEqual(comment_count("Note", new_note.name), 1)

	def test_relink_across_doctypes_with_shared_name(self):
		"""relinking to a different doctype that shares the old parent's name must still
		clear the old parent's comment cache (https://github.com/frappe/frappe/issues/4513)"""
		shared_name = "test-relink-shared-name"
		frappe.delete_doc_if_exists("Role", shared_name)
		frappe.delete_doc_if_exists("Tag", shared_name)

		old_parent = frappe.get_doc({"doctype": "Role", "role_name": shared_name}).insert(
			ignore_permissions=True
		)
		new_parent = frappe.get_doc({"doctype": "Tag", "name": shared_name}).insert(ignore_permissions=True)
		self.assertEqual(old_parent.name, new_parent.name)

		comm = frappe.get_doc(
			{
				"doctype": "Communication",
				"communication_type": "Communication",
				"content": "Test relink across doctypes",
				"reference_doctype": "Role",
				"reference_name": old_parent.name,
			}
		).insert(ignore_permissions=True)

		def comment_count(doctype, name):
			_comments = frappe.db.get_value(doctype, name, "_comments") or "[]"
			return len(json.loads(_comments))

		self.assertEqual(comment_count("Role", old_parent.name), 1)
		self.assertEqual(comment_count("Tag", new_parent.name), 0)

		relink(comm.name, reference_doctype="Tag", reference_name=new_parent.name)

		self.assertEqual(comment_count("Role", old_parent.name), 0)
		self.assertEqual(comment_count("Tag", new_parent.name), 1)

	def test_relink_noop_for_non_communication_type(self):
		"""relink() must only act on communication_type "Communication"; the DB update
		it issues never touches other types, so any comment-cache change alongside it
		would desync from the (unmoved) row (https://github.com/frappe/frappe/issues/4513)"""
		frappe.delete_doc_if_exists("Note", "test relink noop - old")
		frappe.delete_doc_if_exists("Note", "test relink noop - new")

		old_note = frappe.get_doc(
			{"doctype": "Note", "title": "test relink noop - old", "content": "old"}
		).insert(ignore_permissions=True)
		new_note = frappe.get_doc(
			{"doctype": "Note", "title": "test relink noop - new", "content": "new"}
		).insert(ignore_permissions=True)

		comm = frappe.get_doc(
			{
				"doctype": "Communication",
				"communication_type": "Automated Message",
				"content": "Test relink noop",
				"reference_doctype": "Note",
				"reference_name": old_note.name,
			}
		).insert(ignore_permissions=True)

		def comment_count(doctype, name):
			_comments = frappe.db.get_value(doctype, name, "_comments") or "[]"
			return len(json.loads(_comments))

		self.assertEqual(comment_count("Note", old_note.name), 1)
		self.assertEqual(comment_count("Note", new_note.name), 0)

		relink(comm.name, reference_doctype="Note", reference_name=new_note.name)

		self.assertEqual(frappe.db.get_value("Communication", comm.name, "reference_name"), old_note.name)
		self.assertEqual(comment_count("Note", old_note.name), 1)
		self.assertEqual(comment_count("Note", new_note.name), 0)

	def test_relink_unlink_clears_old_parent_cache(self):
		"""relinking to no reference (reference_name=None) must still clear the old
		parent's cached comment entry (https://github.com/frappe/frappe/issues/4513)"""
		frappe.delete_doc_if_exists("Note", "test relink unlink - old")

		old_note = frappe.get_doc(
			{"doctype": "Note", "title": "test relink unlink - old", "content": "old"}
		).insert(ignore_permissions=True)

		comm = frappe.get_doc(
			{
				"doctype": "Communication",
				"communication_type": "Communication",
				"content": "Test relink unlink",
				"reference_doctype": "Note",
				"reference_name": old_note.name,
			}
		).insert(ignore_permissions=True)

		def comment_count(doctype, name):
			_comments = frappe.db.get_value(doctype, name, "_comments") or "[]"
			return len(json.loads(_comments))

		self.assertEqual(comment_count("Note", old_note.name), 1)

		relink(comm.name, reference_doctype=None, reference_name=None)

		self.assertIsNone(frappe.db.get_value("Communication", comm.name, "reference_name"))
		self.assertEqual(comment_count("Note", old_note.name), 0)

	def test_relink_runs_server_script(self):
		"""relink() bypasses Document.save(), so it must announce the change itself for
		anything to be able to react to a communication being relinked"""
		frappe.delete_doc_if_exists("Note", "test relink server script - old")
		frappe.delete_doc_if_exists("Note", "test relink server script - new")

		old_note = frappe.get_doc(
			{"doctype": "Note", "title": "test relink server script - old", "content": "old"}
		).insert(ignore_permissions=True)
		new_note = frappe.get_doc(
			{"doctype": "Note", "title": "test relink server script - new", "content": "new"}
		).insert(ignore_permissions=True)

		comm = frappe.get_doc(
			{
				"doctype": "Communication",
				"communication_type": "Communication",
				"content": "Test relink server script",
				"reference_doctype": "Note",
				"reference_name": old_note.name,
			}
		).insert(ignore_permissions=True)

		# the doc handed to the script must already carry the new reference and status
		script_body = textwrap.dedent(
			"""
			if doc.status == "Linked":
				frappe.db.set_value("Note", doc.reference_name, "content", "relinked")
			"""
		)

		self.enterContext(self.enable_safe_exec())
		frappe.get_doc("User", "Administrator").add_roles("Script Manager")
		script = frappe.get_doc(
			{
				"doctype": "Server Script",
				"name": "test_relink_marks_note",
				"script_type": "DocType Event",
				"reference_doctype": "Communication",
				"doctype_event": "After Communication Relink",
				"script": script_body,
			}
		).insert(ignore_permissions=True)
		self.addCleanup(frappe.client_cache.delete_value, "server_script_map")
		self.addCleanup(script.delete, ignore_permissions=True)
		frappe.client_cache.delete_value("server_script_map")

		relink(comm.name, reference_doctype="Note", reference_name=new_note.name)

		self.assertEqual(frappe.db.get_value("Note", new_note.name, "content"), "relinked")
		self.assertEqual(frappe.db.get_value("Note", old_note.name, "content"), "old")

	def test_save_updates_comment_count(self):
		"""changing reference_doctype/reference_name via Document.save() (not just relink())
		must also move the cached comment entry (https://github.com/frappe/frappe/issues/4513)"""
		frappe.delete_doc_if_exists("Note", "test save comment count - old")
		frappe.delete_doc_if_exists("Note", "test save comment count - new")

		old_note = frappe.get_doc(
			{"doctype": "Note", "title": "test save comment count - old", "content": "old"}
		).insert(ignore_permissions=True)
		new_note = frappe.get_doc(
			{"doctype": "Note", "title": "test save comment count - new", "content": "new"}
		).insert(ignore_permissions=True)

		comm = frappe.get_doc(
			{
				"doctype": "Communication",
				"communication_type": "Communication",
				"content": "Test save comment count",
				"reference_doctype": "Note",
				"reference_name": old_note.name,
			}
		).insert(ignore_permissions=True)

		def comment_count(doctype, name):
			_comments = frappe.db.get_value(doctype, name, "_comments") or "[]"
			return len(json.loads(_comments))

		self.assertEqual(comment_count("Note", old_note.name), 1)
		self.assertEqual(comment_count("Note", new_note.name), 0)

		comm.reference_name = new_note.name
		comm.save(ignore_permissions=True)

		self.assertEqual(comment_count("Note", old_note.name), 0)
		self.assertEqual(comment_count("Note", new_note.name), 1)

	def test_get_communication_data(self):
		from frappe.desk.form.load import get_communication_data

		frappe.delete_doc_if_exists("Note", "get communication data")

		note = frappe.get_doc(
			{"doctype": "Note", "title": "get communication data", "content": "get communication data"}
		).insert(ignore_permissions=True)

		comm_note_1 = frappe.get_doc(
			{
				"doctype": "Communication",
				"communication_type": "Communication",
				"content": "Test Get Communication Data 1",
				"communication_medium": "Email",
			}
		).insert(ignore_permissions=True)

		comm_note_1.add_link(link_doctype="Note", link_name=note.name, autosave=True)

		comm_note_2 = frappe.get_doc(
			{
				"doctype": "Communication",
				"communication_type": "Communication",
				"content": "Test Get Communication Data 2",
				"communication_medium": "Email",
			}
		).insert(ignore_permissions=True)

		comm_note_2.add_link(link_doctype="Note", link_name=note.name, autosave=True)

		comms = get_communication_data("Note", note.name, as_dict=True)

		data = [comm.name for comm in comms]
		self.assertIn(comm_note_1.name, data)
		self.assertIn(comm_note_2.name, data)

	def test_parse_email(self):
		to = "Jon Doe <jon.doe@example.org>"
		cc = """=?UTF-8?Q?Max_Mu=C3=9F?= <max.muss@examle.org>,
	erp+Customer=Plus%2BCompany@example.org,
	erp+Customer+Space%20Company@example.org,
	erp+Customer+Space+Company+Plus+Encoded@example.org"""
		bcc = ""

		results = list(parse_email([to, cc, bcc]))
		self.assertEqual(
			[
				("Customer", "Plus+Company"),
				("Customer", "Space Company"),
				("Customer", "Space Company Plus Encoded"),
			],
			results,
		)

		results = list(parse_email([to, bcc]))
		self.assertEqual(results, [])

		to = "jane.doe+A+Test@example.org"
		cc = ""
		bcc = "=?UTF-8?Q?Max_Mu=C3=9F?= <max.muss+Note=Very%20important@examle.org>"
		results = list(parse_email([to, cc, bcc]))
		self.assertEqual([("A", "Test"), ("Note", "Very important")], results)

	def test_parse_email_keeps_doctype_case(self):
		results = list(parse_email(["erp+ToDo=TASK-0001@example.org"]))
		self.assertEqual([("ToDo", "TASK-0001")], results)

	def test_timeline_link_from_doctype_in_address(self):
		create_email_account()

		todo = frappe.get_doc({"doctype": "ToDo", "description": "Email linking case test"}).insert(
			ignore_permissions=True
		)
		note = frappe.get_doc(
			{"doctype": "Note", "title": "Email linking case test", "content": "Email linking case test"}
		).insert(ignore_permissions=True)

		for doctype_in_address, doctype, docname in (
			("ToDo", "ToDo", todo.name),
			("note", "Note", note.name),
		):
			comm = frappe.get_doc(
				{
					"doctype": "Communication",
					"communication_type": "Communication",
					"communication_medium": "Email",
					"content": "Email linking case test",
					"sender": "sender@example.com",
					"recipients": f"test_comm+{doctype_in_address}={docname}@example.com",
				}
			).insert(ignore_permissions=True)

			self.assertEqual((doctype, docname), (comm.reference_doctype, comm.reference_name))
			self.assertIn((doctype, docname), [(d.link_doctype, d.link_name) for d in comm.timeline_links])

	def test_get_emails(self):
		emails = get_emails(
			[
				"comm_recipient+DocType+DocName@example.com",
				'"First, LastName" <first.lastname@email.com>',
				"test@user.com",
			]
		)

		self.assertEqual(emails[0], "comm_recipient+DocType+DocName@example.com")
		self.assertEqual(emails[1], "first.lastname@email.com")
		self.assertEqual(emails[2], "test@user.com")

	def test_signature_in_email_content(self):
		email_account = create_email_account()
		signature = email_account.signature
		base_communication = {
			"doctype": "Communication",
			"communication_medium": "Email",
			"subject": "Document Link in Email",
			"sender": "comm_sender@example.com",
		}
		comm_with_signature = frappe.get_doc(
			base_communication
			| {
				"content": f"""<div class="ql-editor read-mode">
				Hi,
				How are you?
				</div><p></p><br><p class="signature">{signature}</p>""",
			}
		).insert(ignore_permissions=True)
		comm_without_signature = frappe.get_doc(
			base_communication
			| {
				"content": """<div class="ql-editor read-mode">
				Hi,
				How are you?
				</div>"""
			}
		).insert(ignore_permissions=True)

		self.assertEqual(comm_with_signature.content, comm_without_signature.content)
		self.assertEqual(comm_with_signature.content.count(signature), 1)
		self.assertEqual(comm_without_signature.content.count(signature), 1)

	def test_make_validates_letterhead(self):
		# Non-existent letterhead must be rejected before reaching the PDF renderer.
		with self.assertRaises(frappe.exceptions.ValidationError):
			make(letterhead="__nonexistent_lh__")

		# Existing letterhead the current user cannot read must also be rejected.
		lh = frappe.get_doc({"doctype": "Letter Head", "letter_head_name": "_Test LH Permission"}).insert(
			ignore_permissions=True
		)
		try:
			frappe.set_user("Guest")
			with self.assertRaises(frappe.PermissionError):
				make(letterhead=lh.name)
		finally:
			frappe.set_user("Administrator")
			lh.delete()

	def test_make_rejects_forbidden_print_before_queuing(self):
		# Attaching a print of a cancelled submittable document that Print Settings forbid
		# must fail in the request, not succeed and then die silently in the Email Queue.
		from frappe.core.doctype.doctype.test_doctype import new_doctype
		from frappe.tests.utils import drop_new_doctypes_on_cleanup

		drop_new_doctypes_on_cleanup(self)
		dt = new_doctype(
			is_submittable=1,
			permissions=[
				{
					"role": "System Manager",
					"read": 1,
					"create": 1,
					"submit": 1,
					"cancel": 1,
					"email": 1,
					"print": 1,
				}
			],
		).insert(ignore_permissions=True)

		invoice = frappe.new_doc(dt.name)
		invoice.insert(ignore_permissions=True)
		invoice.submit()
		invoice.cancel()

		sender = frappe.get_doc(
			{
				"doctype": "User",
				"email": "priya.nair@example.com",
				"first_name": "Priya",
				"roles": [{"role": "System Manager"}],
			}
		).insert(ignore_permissions=True)
		self.addCleanup(frappe.delete_doc, "User", sender.name, force=True, ignore_missing=True)

		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user(sender.name)

		with self.change_settings("Print Settings", allow_print_for_cancelled=0):
			with self.assertRaisesRegex(frappe.PermissionError, "cancelled"):
				make(
					doctype=dt.name,
					name=invoice.name,
					subject="Payment Receipt",
					content="The receipt is attached.",
					print_format="Standard",
				)

	def test_make_without_reference_requires_create_permission(self):
		user = frappe.get_doc(
			{
				"doctype": "User",
				"email": "comm_make_perm@example.com",
				"first_name": "Comm Make",
				"user_type": "Website User",
			}
		).insert(ignore_permissions=True)
		self.addCleanup(user.delete)

		frappe.set_user(user.name)
		self.addCleanup(frappe.set_user, "Administrator")
		for args in ({}, {"doctype": "User"}, {"name": "Administrator"}):
			with self.assertRaises(frappe.PermissionError):
				make(
					recipients="recipient@example.com",
					content="test",
					subject="test",
					sender="spoofed@example.com",
					send_email=1,
					**args,
				)

	def test_single_document_access_follows_email_account_scope(self):
		user = frappe.get_doc(
			{
				"doctype": "User",
				"email": "comm_scope@example.com",
				"first_name": "Comm Scope",
				"roles": [{"role": "Inbox User"}],
			}
		).insert(ignore_permissions=True)
		self.addCleanup(user.delete)

		def new_communication(medium):
			return frappe.get_doc(
				{
					"doctype": "Communication",
					"communication_type": "Communication",
					"communication_medium": medium,
					"sent_or_received": "Received",
					"sender": "sender@example.com",
					"subject": "scope test",
				}
			).insert(ignore_permissions=True)

		email, phone = new_communication("Email"), new_communication("Phone")
		for ptype in ("read", "delete", "export"):
			self.assertFalse(frappe.has_permission("Communication", ptype, doc=email, user=user.name))
			self.assertTrue(frappe.has_permission("Communication", ptype, doc=phone, user=user.name))

	def test_single_document_access_with_linked_email_account(self):
		account = create_email_account()
		user = frappe.get_doc(
			{
				"doctype": "User",
				"email": "comm_linked@example.com",
				"first_name": "Comm Linked",
				"roles": [{"role": "Inbox User"}],
				"user_emails": [{"email_account": account.name}],
			}
		).insert(ignore_permissions=True)
		self.addCleanup(user.delete)

		def new_communication(**kwargs):
			return frappe.get_doc(
				{
					"doctype": "Communication",
					"communication_type": "Communication",
					"sent_or_received": "Received",
					"sender": "sender@example.com",
					"subject": "scope test",
					**kwargs,
				}
			).insert(ignore_permissions=True)

		linked = new_communication(communication_medium="Email", email_account=account.name)
		unlinked = new_communication(communication_medium="Email")
		phone = new_communication(communication_medium="Phone")
		for ptype in ("read", "delete", "export"):
			self.assertTrue(frappe.has_permission("Communication", ptype, doc=linked, user=user.name))
			self.assertFalse(frappe.has_permission("Communication", ptype, doc=unlinked, user=user.name))
			self.assertTrue(frappe.has_permission("Communication", ptype, doc=phone, user=user.name))

	def test_mark_as_spam(self):
		frappe.get_doc(
			{
				"doctype": "Email Rule",
				"email_id": "spammer@example.com",
				"is_spam": 1,
			}
		).insert(ignore_permissions=True)

		spam_comm: Communication = frappe.get_doc(
			{
				"doctype": "Communication",
				"communication_medium": "Email",
				"subject": "This is spam",
				"sender": "spammer@example.com",
				"recipients": "comm_recipient@example.com",
				"sent_or_received": "Received",
			}
		).insert(ignore_permissions=True)

		self.assertEqual(spam_comm.email_status, "Spam")

		normal_comm: Communication = frappe.get_doc(
			{
				"doctype": "Communication",
				"communication_medium": "Email",
				"subject": "This is spam",
				"sender": "friendlyhuman@example.com",
				"recipients": "comm_recipient@example.com",
				"sent_or_received": "Received",
			}
		).insert(ignore_permissions=True)
		self.assertNotEqual(normal_comm.email_status, "Spam")


class TestCommunicationEmailMixin(IntegrationTestCase):
	def new_communication(self, recipients=None, cc=None, bcc=None) -> Communication:
		recipients = ", ".join(recipients or [])
		cc = ", ".join(cc or [])
		bcc = ", ".join(bcc or [])

		return frappe.get_doc(
			{
				"doctype": "Communication",
				"communication_type": "Communication",
				"communication_medium": "Email",
				"content": "Test content",
				"recipients": recipients,
				"cc": cc,
				"bcc": bcc,
				"sender": "sender@test.com",
			}
		).insert(ignore_permissions=True)

	def new_user(self, email, **user_data):
		if user := get_user_by_email(email):
			return frappe.get_doc("User", user)

		user_data.setdefault("first_name", "first_name")
		user = frappe.new_doc("User")
		user.email = email
		user.update(user_data)
		user.insert(ignore_permissions=True)
		return user

	def test_recipients(self):
		to_list = ["to@test.com", "receiver <to+1@test.com>", "to@test.com"]
		comm = self.new_communication(recipients=to_list)
		res = comm.get_mail_recipients_with_displayname()
		self.assertCountEqual(res, ["to@test.com", "receiver <to+1@test.com>"])
		comm.delete()

	def test_cc(self):
		def test(assertion, cc_list=None, set_user_as=None, include_sender=False, thread_notify=False):
			user = self.new_user(email="cc+1@test.com", thread_notify=thread_notify)
			if set_user_as:
				frappe.set_user(set_user_as)

			comm = self.new_communication(recipients=["to@test.com"], cc=cc_list)
			res = comm.get_mail_cc_with_displayname(include_sender=include_sender)

			frappe.set_user("Administrator")
			user.delete()
			comm.delete()

			self.assertEqual(res, assertion)

		# test filter_thread_notification_disbled_users and filter_mail_recipients
		test(["cc <cc+2@test.com>"], cc_list=["cc+1@test.com", "cc <cc+2@test.com>", "to@test.com"])

		# test include_sender
		test(["sender@test.com"], include_sender=True, thread_notify=True)
		test(["cc+1@test.com"], include_sender=True, thread_notify=True, set_user_as="cc+1@test.com")

	def test_bcc(self):
		bcc_list = [
			"bcc+1@test.com",
			"cc <bcc+2@test.com>",
		]
		user = self.new_user(email="bcc+2@test.com", enabled=0)
		comm = self.new_communication(bcc=bcc_list)
		res = comm.get_mail_bcc_with_displayname()
		# Disabled users have thread_notify disabled, so they'll be removed from the list
		self.assertCountEqual(res, bcc_list[:1])
		user.delete()
		comm.delete()

	def test_sendmail(self):
		to_list = ["to <to@test.com>"]
		cc_list = ["cc <cc+1@test.com>", "cc <cc+2@test.com>"]

		comm = self.new_communication(recipients=to_list, cc=cc_list)
		comm.send_email()
		doc = EmailQueue.find_one_by_filters(communication=comm.name)
		mail_receivers = [each.recipient for each in doc.recipients]
		self.assertIsNotNone(doc)
		self.assertCountEqual(to_list + cc_list, mail_receivers)
		doc.delete()
		comm.delete()

	def make_as_administrator(self, **kwargs) -> Communication:
		create_email_account()
		reference = frappe.new_doc("ToDo", description="Mail as Administrator").insert(
			ignore_permissions=True
		)
		name = make(
			doctype="ToDo",
			name=reference.name,
			content="Test content",
			subject="Test subject",
			recipients="someone@example.com",
			send_email=True,
			**kwargs,
		)["name"]
		return frappe.get_doc("Communication", name)

	def test_administrator_with_a_full_name_is_sent_as_its_email(self):
		comm = self.make_as_administrator(sender="Administrator", sender_full_name="Automation")

		self.assertEqual(comm.sender, frappe.db.get_value("User", "Administrator", "email"))
		self.assertEqual(comm.sender_full_name, "Automation")
		self.assertTrue(EmailQueue.find_one_by_filters(communication=comm.name))

	def test_guest_with_a_full_name_is_sent_from_the_outgoing_account(self):
		comm = self.make_as_administrator(sender="Guest", sender_full_name="Website")

		self.assertIsNone(comm.sender)
		self.assertEqual(comm.sender_full_name, "Website")
		self.assertIn(
			"<test_comm@example.com>", EmailQueue.find_one_by_filters(communication=comm.name).sender
		)

	def test_mail_a_user_sends_for_administrator_goes_as_administrator(self):
		with self.set_user("test@example.com"):
			comm = self.make_as_administrator(sender=get_mail_sender("Administrator"))

		self.assertEqual(comm.sender, frappe.db.get_value("User", "Administrator", "email"))

	def new_inbound_communication(self, assignee, in_reply_to=None) -> Communication:
		reference = frappe.new_doc("ToDo", description="Inbound mail").insert(ignore_permissions=True)
		frappe.new_doc(
			"ToDo",
			description="Assigned",
			allocated_to=assignee.name,
			reference_type="ToDo",
			reference_name=reference.name,
		).insert(ignore_permissions=True)

		comm = self.new_communication(recipients=["support@example.com"])
		comm.db_set(
			{
				"reference_doctype": "ToDo",
				"reference_name": reference.name,
				"sent_or_received": "Received",
				"in_reply_to": in_reply_to,
			}
		)
		return comm

	def test_inbound_notification_is_addressed_to_assignee(self):
		assignee = self.new_user(email="inbound.assignee@example.com", thread_notify=1)

		with self.set_user("test@example.com"):
			comm = self.new_inbound_communication(assignee)
			comm.send_email(is_inbound_mail_communcation=True)

		queue = EmailQueue.find_one_by_filters(communication=comm.name)
		message = email.message_from_string(queue.message)

		self.assertCountEqual(message["To"].split(", "), ["test@example.com", assignee.email])
		self.assertIsNone(message["CC"])
		self.assertFalse(queue.show_as_cc)
		self.assertCountEqual(
			[row.recipient for row in queue.recipients], ["test@example.com", assignee.email]
		)

	def test_inbound_copy_of_reply_is_a_notification_from_the_account(self):
		assignee = self.new_user(email="inbound.assignee@example.com", thread_notify=1)

		with self.set_user("test@example.com"):
			parent = self.new_communication(recipients=["sender@test.com"])
			comm = self.new_inbound_communication(assignee, in_reply_to=parent.name)
			comm.send_email(is_inbound_mail_communcation=True)

		queue = EmailQueue.find_one_by_filters(communication=comm.name)
		message = email.message_from_string(queue.message)
		html = next(
			part.get_payload(decode=True).decode()
			for part in message.walk()
			if part.get_content_type() == "text/html"
		)
		account = EmailAccount.find_outgoing(match_by_doctype="ToDo")

		self.assertEqual(parseaddr(message["From"]), (account.name, account.email_id))
		self.assertEqual(message["Reply-To"], comm.get_incoming_email_account().email_id)
		self.assertIn(f"New Email on {comm.reference_name}", html)
		self.assertIn("sender@test.com", html)
		self.assertIn("Test content", html)
		self.assertIn(get_url_to_form("ToDo", comm.reference_name), html)

	def test_add_attachments_by_filename(self):
		to_list = ["to <to@test.com>"]
		comm = self.new_communication(recipients=to_list)

		file = frappe.new_doc("File")
		file.file_name = "test_add_attachments_by_filename.txt"
		file.content = "test_add_attachments_by_filename"
		file.insert(ignore_permissions=True)

		add_attachments(comm.name, [file.name])

		attached_file_name, attached_content_hash = frappe.db.get_value(
			"File",
			{"attached_to_name": comm.name, "attached_to_doctype": comm.doctype},
			["file_name", "content_hash"],
		)
		self.assertEqual(attached_content_hash, file.content_hash)
		self.assertEqual(attached_file_name, file.file_name)

	def test_add_attachments_by_file_content(self):
		to_list = ["to <to@test.com>"]
		comm = self.new_communication(recipients=to_list)
		file_name = "test_add_attachments_by_file_content.txt"
		file_content = "test_add_attachments_by_file_content"
		add_attachments(comm.name, [{"fcontent": file_content, "fname": file_name}])
		attached_file_name = frappe.db.get_value(
			"File",
			{"attached_to_name": comm.name, "attached_to_doctype": comm.doctype},
		)
		attached_file = frappe.get_doc("File", attached_file_name)
		self.assertEqual(attached_file.file_name, file_name)
		self.assertEqual(attached_file.get_content(), file_content)

	def test_undo_email_send(self):
		"""Undo should delete Communication and Email Queue, and return original data."""
		comm = self.new_communication(recipients=["to@test.com"])
		comm.sent_or_received = "Sent"
		comm.save(ignore_permissions=True)

		eq = frappe.get_doc(
			{
				"doctype": "Email Queue",
				"sender": "Test <test@example.com>",
				"message": "Test message",
				"status": "Not Sent",
				"priority": 1,
				"communication": comm.name,
				"recipients": [{"recipient": "to@test.com", "status": "Not Sent"}],
			}
		).insert(ignore_permissions=True)

		result = undo_email_send(comm.name)

		self.assertFalse(frappe.db.exists("Communication", comm.name))
		self.assertFalse(frappe.db.exists("Email Queue", eq.name))
		self.assertFalse(frappe.db.exists("Email Queue Recipient", {"parent": eq.name}))
		self.assertEqual(result["subject"], comm.subject)
		self.assertEqual(result["recipients"], comm.recipients)

	def test_undo_email_send_fails_for_different_user(self):
		"""Undo should fail if the current user is not the owner."""
		comm = self.new_communication(recipients=["to@test.com"])
		comm.sent_or_received = "Sent"
		comm.save(ignore_permissions=True)
		frappe.db.set_value("Communication", comm.name, "owner", "other@test.com")

		with self.assertRaises(frappe.exceptions.ValidationError):
			undo_email_send(comm.name)

		self.assertTrue(frappe.db.exists("Communication", comm.name))

	def test_undo_email_send_fails_after_time_window(self):
		"""Undo should fail if the 10-second window has passed."""
		comm = self.new_communication(recipients=["to@test.com"])
		comm.sent_or_received = "Sent"
		comm.save(ignore_permissions=True)

		with self.freeze_time(add_to_date(now_datetime(), seconds=12)):
			with self.assertRaises(frappe.exceptions.ValidationError):
				undo_email_send(comm.name)

		self.assertTrue(frappe.db.exists("Communication", comm.name))

	def test_undo_email_send_fails_if_already_sent(self):
		"""Undo should fail if Email Queue status is not 'Not Sent'."""
		comm = self.new_communication(recipients=["to@test.com"])
		comm.sent_or_received = "Sent"
		comm.save(ignore_permissions=True)

		frappe.get_doc(
			{
				"doctype": "Email Queue",
				"sender": "Test <test@example.com>",
				"message": "Test message",
				"status": "Sent",
				"priority": 1,
				"communication": comm.name,
				"recipients": [{"recipient": "to@test.com", "status": "Sent"}],
			}
		).insert(ignore_permissions=True)

		with self.assertRaises(frappe.exceptions.ValidationError):
			undo_email_send(comm.name)

		self.assertTrue(frappe.db.exists("Communication", comm.name))


def create_email_account() -> "EmailAccount":
	for name in frappe.get_all("Email Account", {"enable_outgoing": 1}, pluck="name"):
		frappe.db.set_value("Email Account", name, {"default_outgoing": 0, "enable_outgoing": 0})
	frappe.delete_doc_if_exists("Email Account", "_Test Comm Account 1")
	frappe.local.outgoing_email_account = {}

	frappe.flags.mute_emails = False
	frappe.flags.sent_mail = None

	return frappe.get_doc(
		{
			"is_default": 1,
			"is_global": 1,
			"doctype": "Email Account",
			"domain": "example.com",
			"append_to": "ToDo",
			"email_account_name": "_Test Comm Account 1",
			"enable_outgoing": 1,
			"default_outgoing": 1,
			"smtp_server": "test.example.com",
			"email_id": "test_comm@example.com",
			"password": "password",
			"add_signature": 1,
			"signature": "\nBest Wishes\nTest Signature",
			"enable_auto_reply": 1,
			"auto_reply_message": "",
			"enable_incoming": 1,
			"notify_if_unreplied": 1,
			"unreplied_for_mins": 20,
			"send_notification_to": "test_comm@example.com",
			"pop3_server": "pop.test.example.com",
			"imap_folder": [{"folder_name": "INBOX", "append_to": "ToDo"}],
			"enable_automatic_linking": 1,
		}
	).insert(ignore_permissions=True)
