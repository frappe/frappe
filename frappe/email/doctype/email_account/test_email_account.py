# Copyright (c) 2015, Frappe Technologies Pvt. Ltd. and Contributors
# License: MIT. See LICENSE

import email
import imaplib
import os
import poplib
import re
import socket
import unittest
from datetime import datetime, timedelta
from unittest.mock import MagicMock, patch

import frappe
from frappe import _
from frappe.core.doctype.communication.email import make
from frappe.desk.form.load import get_attachments
from frappe.email.doctype.email_account.email_account import EmailAccount, notify_unreplied
from frappe.email.email_body import get_message_id
from frappe.email.receive import Email, InboundMail, SentEmailInInboxError
from frappe.email.utils import get_connection_error_message
from frappe.tests import IntegrationTestCase
from frappe.utils import get_user_by_email


class TestEmailAccount(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		email_account = frappe.get_doc("Email Account", "_Test Email Account 1")
		email_account.db_set("enable_incoming", 1)
		email_account.db_set("enable_auto_reply", 1)
		email_account.db_set("use_imap", 1)

	@classmethod
	def tearDownClass(cls):
		email_account = frappe.get_doc("Email Account", "_Test Email Account 1")
		email_account.db_set("enable_incoming", 0)

	def setUp(self):
		frappe.flags.mute_emails = False
		frappe.flags.sent_mail = None
		frappe.db.delete("Email Queue")
		frappe.db.delete("Unhandled Email")

	def get_test_mail(self, fname):
		with open(os.path.join(os.path.dirname(__file__), "test_mails", fname)) as f:
			return f.read()

	def test_incoming(self):
		cleanup("test_sender@example.com")

		messages = {
			# append_to = ToDo
			'"INBOX"': {
				"latest_messages": [self.get_test_mail("incoming-1.raw")],
				"seen_status": {2: "UNSEEN"},
				"uid_list": [2],
			}
		}

		email_account = frappe.get_doc("Email Account", "_Test Email Account 1")
		TestEmailAccount.mocked_email_receive(email_account, messages)

		comm = frappe.get_doc("Communication", {"sender": "test_sender@example.com"})
		self.assertTrue("test_receiver@example.com" in comm.recipients)
		# check if todo is created
		self.assertTrue(frappe.db.get_value(comm.reference_doctype, comm.reference_name, "name"))

	def test_unread_notification(self):
		todo = frappe.get_last_doc("ToDo")

		comm = frappe.new_doc(
			"Communication",
			sender="test_sender@example.com",
			subject="test unread reminder",
			sent_or_received="Received",
			reference_doctype=todo.doctype,
			reference_name=todo.name,
			email_account="_Test Email Account 1",
		)
		comm.insert()
		comm.db_set("creation", datetime.now() - timedelta(seconds=30 * 60))

		frappe.db.delete("Email Queue")
		notify_unreplied()
		self.assertTrue(
			frappe.db.get_value(
				"Email Queue",
				{
					"reference_doctype": comm.reference_doctype,
					"reference_name": comm.reference_name,
				},
			)
		)

	def test_incoming_with_attach(self):
		cleanup("test_sender@example.com")

		existing_file = frappe.get_doc({"doctype": "File", "file_name": "erpnext-conf-14.png"})
		frappe.delete_doc("File", existing_file.name)

		messages = {
			# append_to = ToDo
			'"INBOX"': {
				"latest_messages": [self.get_test_mail("incoming-2.raw")],
				"seen_status": {2: "UNSEEN"},
				"uid_list": [2],
			}
		}

		email_account = frappe.get_doc("Email Account", "_Test Email Account 1")
		TestEmailAccount.mocked_email_receive(email_account, messages)

		comm = frappe.get_doc("Communication", {"sender": "test_sender@example.com"})
		self.assertTrue("test_receiver@example.com" in comm.recipients)

		# check attachment
		attachments = get_attachments(comm.doctype, comm.name)
		self.assertTrue("erpnext-conf-14.png" in [f.file_name for f in attachments])

		# cleanup
		existing_file = frappe.get_doc({"doctype": "File", "file_name": "erpnext-conf-14.png"})
		frappe.delete_doc("File", existing_file.name)

	def test_incoming_attached_email_from_outlook_plain_text_only(self):
		cleanup("test_sender@example.com")

		messages = {
			# append_to = ToDo
			'"INBOX"': {
				"latest_messages": [self.get_test_mail("incoming-3.raw")],
				"seen_status": {2: "UNSEEN"},
				"uid_list": [2],
			}
		}

		email_account = frappe.get_doc("Email Account", "_Test Email Account 1")
		TestEmailAccount.mocked_email_receive(email_account, messages)

		comm = frappe.get_doc("Communication", {"sender": "test_sender@example.com"})
		self.assertTrue('From: "Microsoft Outlook" &lt;test_sender@example.com&gt;' in comm.content)
		self.assertTrue(
			"This is an e-mail message sent automatically by Microsoft Outlook while" in comm.content
		)

	def test_incoming_attached_email_from_outlook_layers(self):
		cleanup("test_sender@example.com")

		messages = {
			# append_to = ToDo
			'"INBOX"': {
				"latest_messages": [self.get_test_mail("incoming-4.raw")],
				"seen_status": {2: "UNSEEN"},
				"uid_list": [2],
			}
		}

		email_account = frappe.get_doc("Email Account", "_Test Email Account 1")
		TestEmailAccount.mocked_email_receive(email_account, messages)

		comm = frappe.get_doc("Communication", {"sender": "test_sender@example.com"})
		self.assertTrue('From: "Microsoft Outlook" &lt;test_sender@example.com&gt;' in comm.content)
		self.assertTrue(
			"This is an e-mail message sent automatically by Microsoft Outlook while" in comm.content
		)

	def test_outgoing(self):
		comm_name = make(
			subject="test-mail-000",
			content="test mail 000",
			recipients="test_receiver@example.com",
			send_email=True,
			sender="test_sender@example.com",
		)["name"]

		sent_mail = email.message_from_string(
			frappe.get_doc(
				"Email Queue",
				{
					"communication": comm_name,
				},
			).message
		)
		self.assertTrue("test-mail-000" in sent_mail.get("Subject"))

	def test_sendmail(self):
		frappe.sendmail(
			sender="test_sender@example.com",
			recipients="test_recipient@example.com",
			content="test mail 001",
			subject="test-mail-001",
			now=True,
		)
		with patch.object(frappe.db, "commit"):
			frappe.db.after_commit.run()

		sent_mail = email.message_from_string(frappe.safe_decode(frappe.flags.sent_mail))
		self.assertTrue("test-mail-001" in sent_mail.get("Subject"))

	@patch.object(EmailAccount, "get_access_token")
	def test_no_smtp_authentication_skips_smtp_login(self, get_access_token):
		email_account = frappe.get_doc("Email Account", "_Test Email Account 1")
		email_account.password = "smtp-password"
		email_account.no_smtp_authentication = 1

		for auth_method in ("Basic", "OAuth"):
			email_account.auth_method = auth_method
			config = email_account.sendmail_config()
			self.assertIsNone(config["password"])
			self.assertFalse(config["use_oauth"])
			self.assertIsNone(config["access_token"])

		get_access_token.assert_not_called()

	def test_print_format(self):
		comm_name = make(
			sender="test_sender@example.com",
			recipients="test_recipient@example.com",
			content="test mail 001",
			subject="test-mail-002",
			doctype="Email Account",
			name="_Test Email Account 1",
			print_format="Standard",
			send_email=True,
		)["name"]
		sent_mail = email.message_from_string(
			frappe.get_doc(
				"Email Queue",
				{
					"communication": comm_name,
				},
			).message
		)
		self.assertTrue("test-mail-002" in sent_mail.get("Subject"))

	def test_threading(self):
		cleanup(["in", ["test_sender@example.com", "test@example.com"]])

		# send
		sent_name = make(
			subject="Test",
			content="test content",
			recipients="test_receiver@example.com",
			sender="test@example.com",
			doctype="ToDo",
			name=frappe.get_last_doc("ToDo").name,
			send_email=True,
		)["name"]

		sent_mail = email.message_from_string(frappe.get_last_doc("Email Queue").message)

		with open(os.path.join(os.path.dirname(__file__), "test_mails", "reply-1.raw")) as f:
			raw = f.read()
			raw = raw.replace("<-- in-reply-to -->", sent_mail.get("Message-Id"))

		# parse reply
		messages = {
			# append_to = ToDo
			'"INBOX"': {"latest_messages": [raw], "seen_status": {2: "UNSEEN"}, "uid_list": [2]}
		}

		email_account = frappe.get_doc("Email Account", "_Test Email Account 1")
		TestEmailAccount.mocked_email_receive(email_account, messages)

		sent = frappe.get_doc("Communication", sent_name)

		comm = frappe.get_doc("Communication", {"sender": "test_sender@example.com"})
		self.assertEqual(comm.reference_doctype, sent.reference_doctype)
		self.assertEqual(comm.reference_name, sent.reference_name)

	def test_threading_by_subject(self):
		cleanup(["in", ["test_sender@example.com", "test@example.com"]])

		with open(os.path.join(os.path.dirname(__file__), "test_mails", "reply-2.raw")) as f:
			test_mails = [f.read()]

		with open(os.path.join(os.path.dirname(__file__), "test_mails", "reply-3.raw")) as f:
			test_mails.append(f.read())

		# parse reply
		messages = {
			# append_to = ToDo
			'"INBOX"': {
				"latest_messages": test_mails,
				"seen_status": {2: "UNSEEN", 3: "UNSEEN"},
				"uid_list": [2, 3],
			}
		}

		email_account = frappe.get_doc("Email Account", "_Test Email Account 1")
		TestEmailAccount.mocked_email_receive(email_account, messages)

		comm_list = frappe.get_all(
			"Communication",
			filters={"sender": "test_sender@example.com"},
			fields=["name", "reference_doctype", "reference_name"],
		)
		# both communications attached to the same reference
		self.assertEqual(comm_list[0].reference_doctype, comm_list[1].reference_doctype)
		self.assertEqual(comm_list[0].reference_name, comm_list[1].reference_name)

	def test_threading_by_message_id(self):
		cleanup()
		frappe.db.delete("Email Queue")

		# reference document for testing
		event = frappe.get_doc(doctype="Event", subject="test-message").insert()

		# send a mail against this
		frappe.sendmail(
			recipients="test@example.com",
			subject="test message for threading",
			message="testing",
			reference_doctype=event.doctype,
			reference_name=event.name,
		)

		last_mail = frappe.get_doc("Email Queue", dict(reference_name=event.name))

		# get test mail with message-id as in-reply-to
		with open(os.path.join(os.path.dirname(__file__), "test_mails", "reply-4.raw")) as f:
			messages = {
				# append_to = ToDo
				'"INBOX"': {
					"latest_messages": [
						f.read().replace("{{ message_id }}", "<" + last_mail.message_id + ">")
					],
					"seen_status": {2: "UNSEEN"},
					"uid_list": [2],
				}
			}

		# pull the mail
		email_account = frappe.get_doc("Email Account", "_Test Email Account 1")
		TestEmailAccount.mocked_email_receive(email_account, messages)

		comm_list = frappe.get_all(
			"Communication",
			filters={"sender": "test_sender@example.com"},
			fields=["name", "reference_doctype", "reference_name"],
		)

		# check if threaded correctly
		self.assertEqual(comm_list[0].reference_doctype, event.doctype)
		self.assertEqual(comm_list[0].reference_name, event.name)

	def test_auto_reply(self):
		cleanup("test_sender@example.com")

		messages = {
			# append_to = ToDo
			'"INBOX"': {
				"latest_messages": [self.get_test_mail("incoming-1.raw")],
				"seen_status": {2: "UNSEEN"},
				"uid_list": [2],
			}
		}

		email_account = frappe.get_doc("Email Account", "_Test Email Account 1")
		TestEmailAccount.mocked_email_receive(email_account, messages)

		comm = frappe.get_doc("Communication", {"sender": "test_sender@example.com"})
		self.assertTrue(
			frappe.db.get_value(
				"Email Queue",
				{"reference_doctype": comm.reference_doctype, "reference_name": comm.reference_name},
			)
		)

		(auto_reply,) = self.get_auto_replies(comm)
		self.assertEqual(auto_reply["Auto-Submitted"], "auto-replied")
		self.assertEqual(auto_reply["In-Reply-To"], f"<{comm.message_id}>")

	def test_no_auto_reply_to_auto_submitted_mail(self):
		cleanup("test_sender@example.com")

		messages = {
			'"INBOX"': {
				"latest_messages": ["Auto-Submitted: auto-replied\n" + self.get_test_mail("incoming-1.raw")],
				"seen_status": {2: "UNSEEN"},
				"uid_list": [2],
			}
		}

		email_account = frappe.get_doc("Email Account", "_Test Email Account 1")
		TestEmailAccount.mocked_email_receive(email_account, messages)

		comm = frappe.get_doc("Communication", {"sender": "test_sender@example.com"})
		self.assertEqual(self.get_auto_replies(comm), [])

	def get_auto_replies(self, communication):
		queues = frappe.get_all(
			"Email Queue",
			filters={
				"reference_doctype": communication.reference_doctype,
				"reference_name": communication.reference_name,
			},
			pluck="name",
		)
		return [
			email.message_from_string(queue.message)
			for queue in (frappe.get_doc("Email Queue", name) for name in queues)
			if communication.sender in [r.recipient for r in queue.recipients]
		]

	def test_inbound_copy_has_own_message_id_and_references(self):
		sent, received, copy_queue = self.receive_reply_to_assigned_todo()
		copy = email.message_from_string(copy_queue.message)

		self.assertRegex(
			copy_queue.message_id, rf"^\d+\.\d+\.\d+\.{received.name}@{re.escape(frappe.local.site)}$"
		)
		self.assertEqual(copy["Message-Id"], f"<{copy_queue.message_id}>")
		self.assertEqual(copy["In-Reply-To"], f"<{sent.message_id}>")
		self.assertEqual(copy["References"], f"<{sent.message_id}> <{received.message_id}>")

	def test_inbound_copy_returning_to_inbox_is_not_duplicated(self):
		_, received, copy_queue = self.receive_reply_to_assigned_todo()
		frappe.db.delete("Email Queue")

		email_account = frappe.get_doc("Email Account", "_Test Email Account 1")
		messages = {'"INBOX"': {"latest_messages": [copy_queue.message], "uid_list": [3]}}
		TestEmailAccount.mocked_email_receive(email_account, messages)

		self.assertEqual(
			frappe.get_all("Communication", {"sent_or_received": "Received"}, pluck="name"), [received.name]
		)

	def test_reply_to_inbound_copy_threads_without_email_queue(self):
		_, received, copy_queue = self.receive_reply_to_assigned_todo()
		copy = email.message_from_string(copy_queue.message)
		self.assert_reply_threads_without_email_queue(received, copy["Message-Id"])

	def test_reply_to_older_inbound_copy_threads_without_email_queue(self):
		_, received, _ = self.receive_reply_to_assigned_todo()
		self.assert_reply_threads_without_email_queue(received, f"<{received.name}@{frappe.local.site}>")

	def assert_reply_threads_without_email_queue(self, received, copy_message_id):
		frappe.db.delete("Email Queue")

		reply = self.get_test_mail("reply-4.raw").replace("{{ message_id }}", copy_message_id)
		email_account = frappe.get_doc("Email Account", "_Test Email Account 1")
		TestEmailAccount.mocked_email_receive(email_account, {'"INBOX"': {"latest_messages": [reply]}})

		reply_communication = frappe.get_doc(
			"Communication", {"message_id": "07D687F6-10AA-4B9F-82DE-27753096164E@gmail.com"}
		)
		self.assertEqual(reply_communication.in_reply_to, received.name)
		self.assertEqual(reply_communication.reference_name, received.reference_name)

	def receive_reply_to_assigned_todo(self):
		"""Receive a reply on a ToDo assigned to test@example.com and return the sent and received
		Communications and the Email Queue of the copy sent to the assignee."""
		cleanup()
		todo = frappe.get_doc(doctype="ToDo", description="Inbound copy").insert()
		frappe.get_doc(
			doctype="ToDo",
			description="Assigned",
			allocated_to=get_user_by_email("test@example.com"),
			reference_type="ToDo",
			reference_name=todo.name,
		).insert()
		sent = make(
			subject="Test",
			content="test content",
			recipients="test_receiver@example.com",
			sender="test@example.com",
			doctype="ToDo",
			name=todo.name,
			send_email=True,
		)["name"]
		sent = frappe.get_doc("Communication", sent)

		reply = self.get_test_mail("reply-1.raw").replace("<-- in-reply-to -->", f"<{sent.message_id}>")
		email_account = frappe.get_doc("Email Account", "_Test Email Account 1")
		TestEmailAccount.mocked_email_receive(email_account, {'"INBOX"': {"latest_messages": [reply]}})

		received = frappe.get_doc("Communication", {"sender": "test_sender@example.com"})
		return sent, received, frappe.get_doc("Email Queue", {"communication": received.name})

	def test_handle_bad_emails(self):
		mail_content = self.get_test_mail(fname="incoming-1.raw")
		message_id = Email(mail_content).mail.get("Message-ID")

		email_account = frappe.get_doc("Email Account", "_Test Email Account 1")
		with patch.object(frappe.db, "commit"):
			email_account.handle_bad_emails(uid=-1, raw=mail_content, reason="Testing")
		self.assertTrue(frappe.db.get_value("Unhandled Email", {"message_id": message_id}))

	def test_handle_bad_encoding(self):
		"""If the email has invalid encoding, it should still be saved as an Unhandled Email."""
		uid = "test invalid encoding"
		mail_content = b"\x80"  # invalid byte

		email_account = frappe.get_doc("Email Account", "_Test Email Account 1")
		with patch.object(frappe.db, "commit"):
			email_account.handle_bad_emails(uid=uid, raw=mail_content, reason="Testing")
		self.assertTrue(frappe.db.get_value("Unhandled Email", {"uid": uid}))

	def test_imap_folder(self):
		# assert tests if imap_folder >= 1 and imap is checked
		email_account = frappe.get_doc("Email Account", "_Test Email Account 1")

		self.assertTrue(email_account.use_imap)
		self.assertTrue(email_account.enable_incoming)
		self.assertTrue(len(email_account.imap_folder) > 0)

	def test_imap_folder_missing(self):
		# Test the Exception in validate() that verifies the imap_folder list
		email_account = frappe.get_doc("Email Account", "_Test Email Account 1")
		email_account.imap_folder = []

		with self.assertRaises(Exception):
			email_account.validate()

	def test_moving_the_default_skips_the_old_default_accounts_checks(self):
		frappe.db.savepoint("move_default")
		self.addCleanup(frappe.db.rollback, save_point="move_default")
		frappe.db.set_value("Email Account", "_Test Email Account 1", "default_outgoing", 1)
		account = frappe.get_doc(
			{
				"doctype": "Email Account",
				"email_account_name": "_Test Move Default",
				"email_id": "move-default@example.com",
				"enable_outgoing": 1,
				"smtp_server": "smtp.example.com",
			}
		).insert()

		def validate(doc):
			if doc.name == "_Test Email Account 1":
				frappe.throw(_("This mailbox needs reconnecting"))

		with (
			self.set_user("test@example.com"),
			patch.object(EmailAccount, "validate", autospec=True, side_effect=validate),
		):
			account.default_outgoing = 1
			account.save()

		self.assertEqual(frappe.db.get_value("Email Account", "_Test Email Account 1", "default_outgoing"), 0)

	def test_validation_surfaces_imap_auth_error(self):
		# auth failure on save must raise, not swallow and leak a NONAUTH LIST error
		email_account = frappe.get_doc("Email Account", "_Test Email Account 1")
		email_account.flags.validate_imap_pop_connection = True

		server = MagicMock()
		server.connect.side_effect = imaplib.IMAP4.error("[AUTHENTICATIONFAILED] Invalid credentials")

		with self.assertRaises(frappe.ValidationError):
			email_account.check_email_server_connection(server, in_receive=True)

	def test_validation_surfaces_imap_connection_error(self):
		# a connection/timeout failure on save must raise too, not swallow into a NONAUTH leak
		email_account = frappe.get_doc("Email Account", "_Test Email Account 1")
		email_account.flags.validate_imap_pop_connection = True

		server = MagicMock()
		server.connect.side_effect = ConnectionRefusedError(111, "Connection refused")

		with self.assertRaisesRegex(frappe.ValidationError, "refused the connection"):
			email_account.check_email_server_connection(server, in_receive=True)

	def test_background_receive_auth_error_disables_account(self):
		email_account = frappe.get_doc("Email Account", "_Test Email Account 1")
		email_account.flags.validate_imap_pop_connection = False

		server = MagicMock()
		server.connect.side_effect = imaplib.IMAP4.error("[AUTHENTICATIONFAILED] Invalid credentials")

		with (
			self.set_user("test@example.com"),
			patch.object(email_account, "handle_incoming_connect_error") as mocked_handler,
			self.assertRaises(imaplib.IMAP4.error),
		):
			email_account.check_email_server_connection(server, in_receive=True)

		mocked_handler.assert_called_once()

	def test_only_login_errors_count_towards_disabling(self):
		email_account = frappe.get_doc("Email Account", "_Test Email Account 1")
		email_account.set_failed_attempts_count(0)
		server = MagicMock()

		for error in (
			imaplib.IMAP4.error("[UNAVAILABLE] Temporary authentication failure"),
			poplib.error_proto(b"-ERR [SYS/TEMP] Temporary system problem. Please try again later."),
			poplib.error_proto(b"-ERR temporary error"),
			imaplib.IMAP4.error("AUTHENTICATE failed."),
			TimeoutError("timed out"),
			ConnectionRefusedError(111, "Connection refused"),
			imaplib.IMAP4.error("[AUTHENTICATIONFAILED] Invalid credentials"),
		):
			server.connect.side_effect = error
			with self.set_user("test@example.com"), self.assertRaises(type(error)):
				email_account.check_email_server_connection(server, in_receive=True)

		self.assertEqual(email_account.get_failed_attempts_count(), 1)

	def test_connection_error_messages(self):
		for error, message in (
			(socket.gaierror(-2, "Name or service not known"), "address could not be found"),
			(TimeoutError("timed out"), "did not respond in time"),
			(
				imaplib.IMAP4.error("[UNAVAILABLE] Temporary authentication failure"),
				"temporarily unavailable",
			),
			(poplib.error_proto(b"-ERR [SYS/TEMP] Try again later"), "temporarily unavailable"),
			(imaplib.IMAP4.error("[AUTHENTICATIONFAILED] Invalid credentials"), "did not accept the login"),
			(imaplib.IMAP4.error("AUTHENTICATE failed."), "did not accept the login"),
			(
				imaplib.IMAP4.error("LOGIN failed."),
				"did not accept the login details. Details: LOGIN failed.",
			),
			(poplib.error_proto(b"-ERR [AUTH] Bad login"), "did not accept the login"),
			(poplib.error_proto(b"-ERR [AUTH] Mot de passe incorrect \xe9"), "did not accept the login"),
			(imaplib.IMAP4.error("Mailbox is locked"), "returned an error. Details: Mailbox is locked"),
		):
			self.assertIn(message, get_connection_error_message(error))

	def test_background_receive_raises_connection_error(self):
		email_account = frappe.get_doc("Email Account", "_Test Email Account 1")

		server = MagicMock()
		server.connect.side_effect = OSError("timed out")

		with self.set_user("test@example.com"), self.assertRaises(OSError):
			email_account.check_email_server_connection(server, in_receive=True)

	def test_append_to(self):
		email_account = frappe.get_doc("Email Account", "_Test Email Account 1")
		mail_content = self.get_test_mail(fname="incoming-2.raw")

		inbound_mail = InboundMail(mail_content, email_account, 12345, 1, "ToDo")
		communication = inbound_mail.process()
		# the append_to for the email is set to ToDO in "_Test Email Account 1"
		self.assertEqual(communication.reference_doctype, "ToDo")
		self.assertTrue(communication.reference_name)
		self.assertTrue(frappe.db.exists(communication.reference_doctype, communication.reference_name))

	@unittest.skip("poorly written and flaky")
	def test_append_to_with_imap_folders(self):
		mail_content_1 = self.get_test_mail(fname="incoming-1.raw")
		mail_content_2 = self.get_test_mail(fname="incoming-2.raw")
		mail_content_3 = self.get_test_mail(fname="incoming-3.raw")

		messages = {
			# append_to = ToDo
			'"INBOX"': {
				"latest_messages": [mail_content_1, mail_content_2],
				"seen_status": {0: "UNSEEN", 1: "UNSEEN"},
				"uid_list": [0, 1],
			},
			# append_to = Communication
			'"Test Folder"': {
				"latest_messages": [mail_content_3],
				"seen_status": {2: "UNSEEN"},
				"uid_list": [2],
			},
		}

		email_account = frappe.get_doc("Email Account", "_Test Email Account 1")
		mails = TestEmailAccount.mocked_get_inbound_mails(email_account, messages)
		self.assertEqual(len(mails), 3)

		inbox_mails = 0
		test_folder_mails = 0

		for mail in mails:
			communication = mail.process()
			if mail.append_to == "ToDo":
				inbox_mails += 1
				self.assertEqual(communication.reference_doctype, "ToDo")
				self.assertTrue(communication.reference_name)
				self.assertTrue(
					frappe.db.exists(communication.reference_doctype, communication.reference_name)
				)
			else:
				test_folder_mails += 1
				self.assertEqual(communication.reference_doctype, None)

		self.assertEqual(inbox_mails, 2)
		self.assertEqual(test_folder_mails, 1)

	def test_email_sync_rule_ignores_reindexed_uids(self):
		email_account = frappe.get_doc(
			doctype="Email Account",
			email_account_name="Test IMAP Sync Account",
			email_id="test_imap_sync@example.com",
			use_imap=1,
			email_sync_option="ALL",
			initial_sync_count=100,
			imap_folder=[{"folder_name": "INBOX", "append_to": "Communication"}],
		).insert(ignore_permissions=True)
		self.addCleanup(email_account.delete)

		communication = frappe.get_doc(
			doctype="Communication",
			communication_type="Communication",
			communication_medium="Email",
			sent_or_received="Received",
			email_account=email_account.name,
			subject="Quotation request",
			sender="sender@example.com",
			uid=-1,
		).insert(ignore_permissions=True)
		self.addCleanup(communication.delete)

		self.assertEqual(email_account.build_email_sync_rule(), "UID 1:101")

	def make_imap_account(self, sync_from_uids):
		email_account = frappe.get_doc(
			doctype="Email Account",
			email_account_name="Test IMAP Folders Account",
			email_id="test_imap_folders@example.com",
			email_server="imap.example.com",
			enable_incoming=1,
			use_imap=1,
			email_sync_option="ALL",
			create_contact=0,
			imap_folder=[
				{"folder_name": folder_name, "uidvalidity": "1", "sync_from_uid": sync_from_uid}
				for folder_name, sync_from_uid in sync_from_uids.items()
			],
		).insert(ignore_permissions=True)

		def delete_account():
			for name in frappe.get_all("Communication", {"email_account": email_account.name}, pluck="name"):
				frappe.delete_doc("Communication", name, force=True)
			frappe.delete_doc("Email Account", email_account.name, force=True)

		self.addCleanup(delete_account)
		return email_account.name

	def get_sync_from_uids(self, email_account):
		return dict(
			frappe.get_all(
				"IMAP Folder", {"parent": email_account}, ["folder_name", "sync_from_uid"], as_list=True
			)
		)

	def test_each_folder_syncs_from_its_own_position(self):
		email_account = self.make_imap_account({"RFQ": 0, "INBOX": 0, "Sales": 0})
		frappe.get_doc(
			doctype="Communication",
			communication_medium="Email",
			sent_or_received="Received",
			email_account=email_account,
			subject="Quotation request rfq-6806",
			sender="sender@example.com",
			message_id="rfq-6806@example.com",
			uid=6806,
		).insert(ignore_permissions=True)
		mailbox = IMAPMailbox({"RFQ": {6806: "rfq-6806"}, "INBOX": {6035: "inbox-6035"}, "Sales": {}})
		receive_from_mailbox(mailbox, email_account)

		mailbox.folders["RFQ"][6807] = "rfq-6807"
		mailbox.folders["INBOX"][6036] = "quotation-42"
		mailbox.folders["Sales"][1] = "quotation-42"
		receive_from_mailbox(mailbox, email_account)

		self.assertTrue(frappe.db.exists("Communication", {"message_id": "rfq-6807@example.com"}))
		self.assertEqual(frappe.db.count("Communication", {"message_id": "quotation-42@example.com"}), 1)
		self.assertEqual(self.get_sync_from_uids(email_account), {"RFQ": 6808, "INBOX": 6037, "Sales": 2})

	def test_uidvalidity_change_keeps_other_folder_position(self):
		email_account = self.make_imap_account({"RFQ": 6807, "INBOX": 6036})
		mailbox = IMAPMailbox(
			{"RFQ": {6806: "rfq-6806"}, "INBOX": {1: "inbox-1", 2: "inbox-2"}}, uidvalidity={"INBOX": 9}
		)
		receive_from_mailbox(mailbox, email_account)

		self.assertEqual(self.get_sync_from_uids(email_account), {"RFQ": 6807, "INBOX": 3})

	def test_failed_mail_keeps_folder_position_behind_it(self):
		email_account = self.make_imap_account({"RFQ": 7})
		mailbox = IMAPMailbox({"RFQ": {7: "rfq-7", 8: "rfq-8"}})
		process = InboundMail.process

		def process_or_fail(mail):
			if mail.uid == "8":
				raise ValueError("attachment could not be saved")
			return process(mail)

		with patch.object(InboundMail, "process", process_or_fail), self.assertRaises(Exception):
			receive_from_mailbox(mailbox, email_account)

		self.assertTrue(frappe.db.exists("Communication", {"message_id": "rfq-7@example.com"}))
		self.assertEqual(self.get_sync_from_uids(email_account), {"RFQ": 8})

	def test_unparseable_mail_keeps_the_rest_of_the_batch(self):
		email_account = self.make_imap_account({"RFQ": 7})
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("test@example.com")
		mailbox = IMAPMailbox({"RFQ": {7: "rfq-7", 8: "rfq-8"}})
		init = InboundMail.__init__

		def init_or_fail(mail, content, email_account, uid=None, *args):
			if uid == "7":
				raise ValueError("header could not be decoded")
			init(mail, content, email_account, uid, *args)

		with patch.object(InboundMail, "__init__", init_or_fail):
			receive_from_mailbox(mailbox, email_account)

		self.assertTrue(frappe.db.exists("Communication", {"message_id": "rfq-8@example.com"}))
		self.assertTrue(frappe.db.exists("Unhandled Email", {"email_account": email_account, "uid": "7"}))

	@patch("frappe.email.receive.EmailServer.connect", return_value=True)
	@patch("frappe.email.receive.EmailServer.select_imap_folder", return_value=True)
	@patch("frappe.email.receive.EmailServer.logout", side_effect=lambda: None)
	def mocked_get_inbound_mails(
		email_account,
		messages=None,
		mocked_logout=None,
		mocked_select_imap_folder=None,
		mocked_connect=None,
	):
		from frappe.email.receive import EmailServer

		if messages is None:
			messages = {}

		def get_mocked_messages(**kwargs):
			return messages.get(kwargs["folder"], {})

		with patch.object(EmailServer, "get_messages", side_effect=get_mocked_messages):
			mails = email_account.get_inbound_mails()

		return mails

	@patch("frappe.email.receive.EmailServer.connect", return_value=True)
	@patch("frappe.email.receive.EmailServer.select_imap_folder", return_value=True)
	@patch("frappe.email.receive.EmailServer.logout", side_effect=lambda: None)
	def mocked_email_receive(
		email_account,
		messages=None,
		mocked_logout=None,
		mocked_select_imap_folder=None,
		mocked_connect=None,
	):
		if messages is None:
			messages = {}

		def get_mocked_messages(**kwargs):
			return messages.get(kwargs["folder"], {})

		from frappe.email.receive import EmailServer

		with (
			patch.object(EmailServer, "get_messages", side_effect=get_mocked_messages),
			patch.object(frappe.db, "commit"),
			patch.object(frappe.db, "rollback"),
		):
			email_account.receive()


class TestInboundMail(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		email_account = frappe.get_doc("Email Account", "_Test Email Account 1")
		email_account.db_set("enable_incoming", 1)

	@classmethod
	def tearDownClass(cls):
		email_account = frappe.get_doc("Email Account", "_Test Email Account 1")
		email_account.db_set("enable_incoming", 0)

	def setUp(self):
		cleanup()
		frappe.db.delete("Email Queue")
		frappe.db.delete("ToDo")

	def get_test_mail(self, fname):
		with open(os.path.join(os.path.dirname(__file__), "test_mails", fname)) as f:
			return f.read()

	def new_doc(self, doctype, **data):
		doc = frappe.new_doc(doctype)
		for field, value in data.items():
			setattr(doc, field, value)
		doc.insert()
		return doc

	def new_communication(self, **kwargs):
		defaults = {"subject": "Test Subject"}
		d = {**defaults, **kwargs}
		return self.new_doc("Communication", **d)

	def new_email_queue(self, **kwargs):
		defaults = {"message_id": get_message_id().strip(" <>")}
		d = {**defaults, **kwargs}
		return self.new_doc("Email Queue", **d)

	def new_todo(self, **kwargs):
		defaults = {"description": "Description"}
		d = {**defaults, **kwargs}
		return self.new_doc("ToDo", **d)

	def test_is_auto_submitted(self):
		email_account = frappe.get_doc("Email Account", "_Test Email Account 1")
		mail_content = self.get_test_mail(fname="incoming-1.raw")
		cases = {
			"": False,
			"Auto-Submitted: no\n": False,
			"Auto-Submitted: auto-replied\n": True,
			"Auto-Submitted: Auto-Generated\n": True,
			"X-Autoreply: yes\n": True,
			"X-Autorespond: yes\n": True,
			"Precedence: bulk\n": True,
			"Precedence: junk\n": True,
			"Precedence: list\n": False,
			"Precedence: first-class\n": False,
		}
		for header, expected in cases.items():
			with self.subTest(header=header):
				self.assertEqual(
					InboundMail(header + mail_content, email_account).is_auto_submitted(), expected
				)

	def test_insert_hooks_know_auto_submitted_mail(self):
		from frappe.core.doctype.communication.communication import Communication

		email_account = frappe.get_doc("Email Account", "_Test Email Account 1")
		mail_content = self.get_test_mail(fname="incoming-1.raw")
		for header, expected in {"": False, "Auto-Submitted: auto-replied\n": True}.items():
			with self.subTest(header=header):
				cleanup("test_sender@example.com")
				seen_in_hook = []
				with patch.object(
					Communication,
					"after_insert",
					autospec=True,
					side_effect=lambda doc: seen_in_hook.append(doc.flags.is_auto_submitted),
				):
					InboundMail(header + mail_content, email_account).process()
				self.assertEqual(seen_in_hook, [expected])

	def test_self_sent_mail(self):
		"""Check that we raise SentEmailInInboxError if the inbound mail is self sent mail."""
		mail_content = self.get_test_mail(fname="incoming-self-sent.raw")
		email_account = frappe.get_doc("Email Account", "_Test Email Account 1")
		inbound_mail = InboundMail(mail_content, email_account, 1, 1)
		with self.assertRaises(SentEmailInInboxError):
			inbound_mail.process()

	def get_reply_from_this_account(self, in_reply_to):
		return (
			self.get_test_mail(fname="reply-4.raw")
			.replace("From: <test_sender@example.com>", "From: <test@example.com>")
			.replace("To: test_in@iwebnotes.com", "To: test_sender@example.com")
			.replace("{{ message_id }}", f"<{in_reply_to}>")
		)

	def test_reply_sent_from_mail_client_is_saved_as_sent(self):
		"""A reply sent from the mailbox itself, e.g. synced from the Sent folder, is an outgoing mail."""
		todo = self.new_todo()
		parent = self.new_communication(
			message_id="parent-message-id",
			sent_or_received="Received",
			reference_doctype="ToDo",
			reference_name=todo.name,
		)
		email_account = frappe.get_doc("Email Account", "_Test Email Account 1")

		communication = InboundMail(
			self.get_reply_from_this_account(parent.message_id), email_account, 12345, 1
		).process()

		self.assertEqual(communication.sent_or_received, "Sent")
		self.assertEqual(communication.in_reply_to, parent.name)
		self.assertEqual((communication.reference_doctype, communication.reference_name), ("ToDo", todo.name))

	def test_sent_mail_synced_back_is_not_duplicated(self):
		"""A mail sent from this site comes back from the Sent folder with the same Message-ID."""
		email_account = frappe.get_doc("Email Account", "_Test Email Account 1")
		mail_content = self.get_reply_from_this_account("parent-message-id")
		message_id = Email(mail_content).message_id
		sent = self.new_communication(message_id=message_id, sent_or_received="Sent")

		communication = InboundMail(mail_content, email_account, 12345, 1).process()

		self.assertEqual(communication.name, sent.name)
		self.assertEqual(frappe.db.count("Communication", {"message_id": message_id}), 1)

	def test_mail_exist_validation(self):
		"""Do not create communication record if the mail is already downloaded into the system."""
		email_account = frappe.get_doc("Email Account", "_Test Email Account 1")
		mail_content = self.get_test_mail(fname="incoming-1.raw")
		message_id = Email(mail_content).message_id
		# Create new communication record in DB
		communication = self.new_communication(
			message_id=message_id, email_account=email_account.name, sent_or_received="Received"
		)

		inbound_mail = InboundMail(mail_content, email_account, 12345, 1)
		new_communication = inbound_mail.process()

		# Make sure that uid is changed to new uid
		self.assertEqual(new_communication.uid, 12345)
		self.assertEqual(communication.name, new_communication.name)

	def test_mail_with_site_as_message_id_is_saved(self):
		email_account = frappe.get_doc("Email Account", "_Test Email Account 1")
		mail_content = self.get_test_mail(fname="incoming-1.raw").replace(
			"<9143999C-8456-4399-9CF1-4A2DA9DD7711@gmail.com>", f"<{frappe.local.site}>"
		)

		communication = InboundMail(mail_content, email_account, 12345, 1).process()

		self.assertEqual(communication.message_id, frappe.local.site)

	def test_find_parent_email_queue(self):
		"""If the mail is reply to the already sent mail, there will be a email queue record."""
		# Create email queue record
		queue_record = self.new_email_queue()

		mail_content = self.get_test_mail(fname="reply-4.raw").replace(
			"{{ message_id }}", queue_record.message_id
		)

		email_account = frappe.get_doc("Email Account", "_Test Email Account 1")
		inbound_mail = InboundMail(mail_content, email_account, 12345, 1)
		parent_queue = inbound_mail.parent_email_queue()
		self.assertEqual(queue_record.name, parent_queue.name)

	def test_find_parent_communication_through_queue(self):
		"""Find parent communication of an inbound mail.
		Cases where parent communication does exist:
		1. No parent communication is the mail is not a reply.

		Cases where parent communication does not exist:
		2. If mail is not a reply to system sent mail, then there can exist co
		"""
		# Create email queue record
		communication = self.new_communication()
		queue_record = self.new_email_queue(communication=communication.name)
		mail_content = self.get_test_mail(fname="reply-4.raw").replace(
			"{{ message_id }}", queue_record.message_id
		)

		email_account = frappe.get_doc("Email Account", "_Test Email Account 1")
		inbound_mail = InboundMail(mail_content, email_account, 12345, 1)
		parent_communication = inbound_mail.parent_communication()
		self.assertEqual(parent_communication.name, communication.name)

	def test_find_parent_communication_for_self_reply(self):
		"""If the inbound email is a reply but not reply to system sent mail.

		Ex: User replied to his/her mail.
		"""
		message_id = "new-message-id"
		mail_content = self.get_test_mail(fname="reply-4.raw").replace("{{ message_id }}", message_id)

		email_account = frappe.get_doc("Email Account", "_Test Email Account 1")
		inbound_mail = InboundMail(mail_content, email_account, 12345, 1)
		parent_communication = inbound_mail.parent_communication()
		self.assertFalse(parent_communication)

		communication = self.new_communication(message_id=message_id)
		inbound_mail = InboundMail(mail_content, email_account, 12345, 1)
		parent_communication = inbound_mail.parent_communication()
		self.assertEqual(parent_communication.name, communication.name)

	def test_find_parent_communication_from_header(self):
		"""Incase of header contains parent communication name"""
		communication = self.new_communication()
		mail_content = self.get_test_mail(fname="reply-4.raw").replace(
			"{{ message_id }}", f"<{communication.name}@{frappe.local.site}>"
		)

		email_account = frappe.get_doc("Email Account", "_Test Email Account 1")
		inbound_mail = InboundMail(mail_content, email_account, 12345, 1)
		parent_communication = inbound_mail.parent_communication()
		self.assertEqual(parent_communication.name, communication.name)

	def test_reference_document(self):
		# Create email queue record
		todo = self.new_todo()
		# communication = self.new_communication(reference_doctype='ToDo', reference_name=todo.name)
		queue_record = self.new_email_queue(reference_doctype="ToDo", reference_name=todo.name)
		mail_content = self.get_test_mail(fname="reply-4.raw").replace(
			"{{ message_id }}", queue_record.message_id
		)

		email_account = frappe.get_doc("Email Account", "_Test Email Account 1")
		inbound_mail = InboundMail(mail_content, email_account, 12345, 1)
		reference_doc = inbound_mail.reference_document()
		self.assertEqual(todo.name, reference_doc.name)

	def test_reference_document_by_record_name_in_subject(self):
		# Create email queue record
		todo = self.new_todo(sender="test_sender@example.com")

		mail_content = self.get_test_mail(fname="incoming-subject-placeholder.raw").replace(
			"{{ subject }}", f"RE: (#{todo.name})"
		)

		email_account = frappe.get_doc("Email Account", "_Test Email Account 1")
		inbound_mail = InboundMail(mail_content, email_account, 12345, 1, "ToDo")
		reference_doc = inbound_mail.reference_document()
		self.assertEqual(todo.name, reference_doc.name)

	def test_reference_document_by_subject_match(self):
		subject = "New todo"
		todo = self.new_todo(sender="test_sender@example.com", description=subject)

		mail_content = self.get_test_mail(fname="incoming-subject-placeholder.raw").replace(
			"{{ subject }}", f"RE: {subject}"
		)
		email_account = frappe.get_doc("Email Account", "_Test Email Account 1")
		inbound_mail = InboundMail(mail_content, email_account, 12345, 1, "ToDo")
		reference_doc = inbound_mail.reference_document()
		self.assertEqual(todo.name, reference_doc.name)

	def test_subject_match_when_append_to_doctype_has_no_subject_field(self):
		"""Inbound mail must not raise when the `Append To` doctype has no subject_field configured."""
		mail_content = self.get_test_mail(fname="incoming-subject-placeholder.raw").replace(
			"{{ subject }}", "RE: An unmatched subject line"
		)
		email_account = frappe.get_doc("Email Account", "_Test Email Account 1")
		inbound_mail = InboundMail(mail_content, email_account, 12345, 1)

		no_subject_fields = frappe._dict(subject_field=None, sender_field=None)
		with patch.object(InboundMail, "get_email_fields", return_value=no_subject_fields):
			# Should return None instead of raising an exception
			self.assertIsNone(inbound_mail.match_record_by_subject_and_sender("ToDo"))

	def test_subject_match_when_append_to_doctype_has_no_sender_field(self):
		"""Subject matching must skip the sender filter (not crash) when sender_field is absent."""
		mail_content = self.get_test_mail(fname="incoming-subject-placeholder.raw").replace(
			"{{ subject }}", "RE: An unmatched subject line"
		)
		email_account = frappe.get_doc("Email Account", "_Test Email Account 1")
		inbound_mail = InboundMail(mail_content, email_account, 12345, 1)

		# subject_field set, sender_field absent: must build the subject filter and skip the sender one.
		no_sender_field = frappe._dict(subject_field="description", sender_field=None)
		with patch.object(InboundMail, "get_email_fields", return_value=no_sender_field):
			self.assertIsNone(inbound_mail.match_record_by_subject_and_sender("ToDo"))

	def test_reference_document_by_subject_match_with_accents(self):
		subject = "Nouvelle tâche à faire 😃"
		todo = self.new_todo(sender="test_sender@example.com", description=subject)

		mail_content = (
			self.get_test_mail(fname="incoming-subject-placeholder.raw")
			.replace("{{ subject }}", f"RE: {subject}")
			.encode("utf-8")
		)  # note: encode to bytes because that's what triggered the error
		email_account = frappe.get_doc("Email Account", "_Test Email Account 1")
		inbound_mail = InboundMail(mail_content, email_account, 12345, 1, "ToDo")
		reference_doc = inbound_mail.reference_document()
		self.assertEqual(todo.name, reference_doc.name)

	def test_inbound_mail_decodes_rfc2047_subject(self):
		subjects = [
			# UTF-8 Quoted-Printable (English)
			(
				"=?UTF-8?Q?New_Notifications?=",
				"RE: New Notifications",
			),
			# UTF-8 Base64 (English)
			(
				"=?UTF-8?B?TmV3IE5vdGlmaWNhdGlvbnM=?=",
				"RE: New Notifications",
			),
			# FWD prefix + Base64 (Russian)
			(
				"FWD: =?UTF-8?B?0J/RgNC40LLQtdGCINC80LjRgA==?=",
				"RE: FWD: Привет мир",
			),
			# RE prefix + Quoted-Printable (Russian)
			(
				"RE: =?UTF-8?Q?=D0=9E=D1=82=D1=87=D0=B5=D1=82_=D0=B3=D0=BE=D1=82=D0=BE=D0=B2?=",
				"RE: RE: Отчет готов",
			),
			# Mixed plain + encoded (number symbol)
			(
				"Invoice =?UTF-8?Q?=E2=84=96_1234?=",
				"RE: Invoice № 1234",
			),
			# Multiple encoded words (split header)
			(
				"=?UTF-8?B?TmV3?= =?UTF-8?B?IE5vdGlmaWNhdGlvbnM=?=",
				"RE: New Notifications",
			),
			# Emoji (Quoted-Printable)
			(
				"=?UTF-8?Q?Deployment_complete_=F0=9F=9A=80?=",
				"RE: Deployment complete 🚀",
			),
			# Lowercase encoding markers
			(
				"=?utf-8?b?TmV3IE5vdGlmaWNhdGlvbnM=?=",
				"RE: New Notifications",
			),
			# ISO-8859-1 Quoted-Printable
			(
				"=?ISO-8859-1?Q?Ol=E1_Mundo?=",
				"RE: Olá Mundo",
			),
			# Encoded word inside sentence
			(
				"Meeting about =?UTF-8?B?0L/RgNC+0LXQutGC?= tomorrow",
				"RE: Meeting about проект tomorrow",
			),
		]

		for subject, expected in subjects:
			mail_content = self.get_test_mail(fname="incoming-subject-placeholder.raw").replace(
				"{{ subject }}", subject
			)
			email_account = frappe.get_doc("Email Account", "_Test Email Account 1")
			inbound_mail = InboundMail(mail_content, email_account, 12345, 1)
			self.assertEqual(inbound_mail.subject, expected)

	def test_create_communication_from_mail(self):
		# Create email queue record
		mail_content = self.get_test_mail(fname="incoming-2.raw")
		email_account = frappe.get_doc("Email Account", "_Test Email Account 1")
		inbound_mail = InboundMail(mail_content, email_account, 12345, 1)
		communication = inbound_mail.process()
		self.assertTrue(communication._attachments)


def cleanup(sender=None):
	filters = {}
	if sender:
		filters.update({"sender": sender})

	names = frappe.get_all("Communication", filters=filters, pluck="name")
	if not names:
		return
	frappe.db.delete("Communication Link", {"parent": ("in", names)})
	frappe.db.delete("Communication", {"name": ("in", names)})


class IMAPMailbox:
	"""IMAP server with per-folder UIDs; like Zoho, a UID range starting past the last UID matches nothing."""

	def __init__(self, folders, uidvalidity=None):
		self.folders = folders
		self.uidvalidity = uidvalidity or {}
		self.selected_folder = None

	def __call__(self, *args, **kwargs):
		return self

	def login(self, *args):
		return "OK", [b""]

	def logout(self):
		return "BYE", [b""]

	def select(self, folder, readonly=False):
		self.selected_folder = self.folders[folder.strip('"')]
		return "OK", [b""]

	def status(self, folder, names):
		folder_name = folder.strip('"')
		uidvalidity = self.uidvalidity.get(folder_name, 1)
		uidnext = max(self.folders[folder_name], default=0) + 1
		return "OK", [f"{folder} (UIDVALIDITY {uidvalidity} UIDNEXT {uidnext})".encode()]

	def uid(self, command, *args):
		mails = self.selected_folder
		if command == "search":
			start, end = args[1].removeprefix("UID ").split(":")
			end = max(mails, default=0) if end == "*" else int(end)
			return "OK", [" ".join(str(uid) for uid in sorted(mails) if int(start) <= uid <= end).encode()]

		uid = int(args[0])
		raw_mail = (
			"From: sender@example.com\r\n"
			"To: test_imap_folders@example.com\r\n"
			f"Subject: Quotation request {mails[uid]}\r\n"
			f"Message-ID: <{mails[uid]}@example.com>\r\n"
			"Content-Type: text/plain\r\n\r\n"
			"Please share the price list.\r\n"
		).encode()
		return "OK", [(f"{uid} (UID {uid} BODY[] {{0}}".encode(), raw_mail), b")"]


def receive_from_mailbox(mailbox, email_account):
	with (
		patch("frappe.email.receive.imaplib.IMAP4", mailbox),
		patch.object(frappe.db, "commit"),
		patch.object(frappe.db, "rollback"),
	):
		frappe.get_doc("Email Account", email_account).receive()
