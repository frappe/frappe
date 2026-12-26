# Copyright (c) 2022, Frappe Technologies Pvt. Ltd. and Contributors
# License: MIT. See LICENSE

import email
import re
from unittest.mock import patch

import requests

import frappe
from frappe.core.doctype.communication.email import make
from frappe.desk.form.load import get_attachments
from frappe.email.doctype.email_account import test_email_account
from frappe.email.doctype.email_queue.email_queue import QueueBuilder
from frappe.query_builder.utils import db_type_is
from frappe.tests import IntegrationTestCase
from frappe.tests.test_query_builder import run_only_if
from frappe.tests.utils import delete_committed_docs, recording_inserts
from frappe.tests.utils.test_capabilities import TestService, requires_test_service
from frappe.utils import get_user_by_email

EXTRA_TEST_RECORD_DEPENDENCIES = ["Email Account"]


class TestEmail(IntegrationTestCase):
	def setUp(self):
		# sending commits (EmailQueue.claim), which would keep the queues and the deletes below
		self.enterContext(patch.object(frappe.db, "commit"))
		frappe.db.delete("Email Unsubscribe")
		frappe.db.delete("Email Queue")
		frappe.db.delete("Email Queue Recipient")

	def test_email_queue(self, send_after=None):
		frappe.sendmail(
			recipients=["test@example.com", "test1@example.com"],
			sender="admin@example.com",
			reference_doctype="User",
			reference_name="Administrator",
			subject="Testing Queue",
			message="This mail is queued!",
			unsubscribe_message="Unsubscribe",
			send_after=send_after,
		)

		email_queue = frappe.db.sql(
			"""select name,message from `tabEmail Queue` where status='Not Sent'""", as_dict=1
		)
		self.assertEqual(len(email_queue), 1)
		queue_recipients = [
			r.recipient
			for r in frappe.db.sql(
				"""SELECT recipient FROM `tabEmail Queue Recipient`
			WHERE status='Not Sent'""",
				as_dict=1,
			)
		]
		self.assertTrue("test@example.com" in queue_recipients)
		self.assertTrue("test1@example.com" in queue_recipients)
		self.assertEqual(len(queue_recipients), 2)
		self.assertTrue("<!--unsubscribe_url-->" in email_queue[0]["message"])

	def test_send_after(self):
		self.test_email_queue(send_after=1)
		from frappe.email.queue import flush
		from frappe.utils import add_to_date, now_datetime

		with self.freeze_time(add_to_date(now_datetime(), seconds=12)):
			flush()
		email_queue = frappe.db.sql("""select name from `tabEmail Queue` where status='Sent'""", as_dict=1)
		self.assertEqual(len(email_queue), 0)

	def test_flush(self):
		self.test_email_queue()
		from frappe.email.queue import flush
		from frappe.utils import add_to_date, now_datetime

		with self.freeze_time(add_to_date(now_datetime(), seconds=12)):
			flush()
		email_queue = frappe.db.sql("""select name from `tabEmail Queue` where status='Sent'""", as_dict=1)
		self.assertEqual(len(email_queue), 1)
		queue_recipients = [
			r.recipient
			for r in frappe.db.sql(
				"""select recipient from `tabEmail Queue Recipient`
			where status='Sent'""",
				as_dict=1,
			)
		]
		self.assertTrue("test@example.com" in queue_recipients)
		self.assertTrue("test1@example.com" in queue_recipients)
		self.assertEqual(len(queue_recipients), 2)
		self.assertTrue("Unsubscribe" in frappe.safe_decode(frappe.flags.sent_mail))

	def test_cc_header_always_visible(self):
		"""Test that CC header is always visible regardless of expose_recipients setting.

		CC (Carbon Copy) should always be visible to all recipients as per email semantics.
		This enables 'Reply All' functionality. If sender wants hidden recipients, they should use BCC.
		"""
		frappe.sendmail(
			recipients=["test@example.com"],
			cc=["test1@example.com"],
			sender="admin@example.com",
			reference_doctype="User",
			reference_name="Administrator",
			subject="Testing CC Header Visibility",
			message="CC should be visible without expose_recipients",
			unsubscribe_message="Unsubscribe",
			# No expose_recipients set - CC should still be visible
		)
		email_queue = frappe.db.sql(
			"""select name from `tabEmail Queue` where status='Not Sent'""", as_dict=1
		)
		self.assertEqual(len(email_queue), 1)
		queue_recipients = [
			r.recipient
			for r in frappe.db.sql(
				"""select recipient from `tabEmail Queue Recipient`
			where status='Not Sent'""",
				as_dict=1,
			)
		]
		self.assertTrue("test@example.com" in queue_recipients)
		self.assertTrue("test1@example.com" in queue_recipients)

		message = frappe.db.sql(
			"""select message from `tabEmail Queue`
			where status='Not Sent'""",
			as_dict=1,
		)[0].message
		# CC should be visible even without expose_recipients
		self.assertTrue("CC: test1@example.com" in message)
		# TO should use placeholder (hidden) when expose_recipients is not set
		self.assertTrue("To: <!--recipient-->" in message)

	def test_cc_header_with_expose_recipients(self):
		"""Test CC and TO visibility when expose_recipients='header' is set.

		With expose_recipients='header', both TO and CC should be visible in headers.
		"""
		frappe.sendmail(
			recipients=["test@example.com"],
			cc=["test1@example.com"],
			sender="admin@example.com",
			reference_doctype="User",
			reference_name="Administrator",
			subject="Testing Email Queue",
			message="This is mail is queued!",
			unsubscribe_message="Unsubscribe",
			expose_recipients="header",
		)
		email_queue = frappe.db.sql(
			"""select name from `tabEmail Queue` where status='Not Sent'""", as_dict=1
		)
		self.assertEqual(len(email_queue), 1)
		queue_recipients = [
			r.recipient
			for r in frappe.db.sql(
				"""select recipient from `tabEmail Queue Recipient`
			where status='Not Sent'""",
				as_dict=1,
			)
		]
		self.assertTrue("test@example.com" in queue_recipients)
		self.assertTrue("test1@example.com" in queue_recipients)

		message = frappe.db.sql(
			"""select message from `tabEmail Queue`
			where status='Not Sent'""",
			as_dict=1,
		)[0].message
		# Both TO and CC should be visible with expose_recipients="header"
		self.assertTrue("To: test@example.com" in message)
		self.assertTrue("CC: test1@example.com" in message)

	def test_cc_footer(self):
		# test if sending with cc's makes it into header
		frappe.sendmail(
			recipients=["test@example.com"],
			cc=["test1@example.com"],
			sender="admin@example.com",
			reference_doctype="User",
			reference_name="Administrator",
			subject="Testing Email Queue",
			message="This is mail is queued!",
			unsubscribe_message="Unsubscribe",
			expose_recipients="footer",
			now=True,
		)
		frappe.db.after_commit.run()
		email_queue = frappe.db.sql("""select name from `tabEmail Queue` where status='Sent'""", as_dict=1)
		self.assertEqual(len(email_queue), 1)
		queue_recipients = [
			r.recipient
			for r in frappe.db.sql(
				"""select recipient from `tabEmail Queue Recipient`
			where status='Sent'""",
				as_dict=1,
			)
		]
		self.assertTrue("test@example.com" in queue_recipients)
		self.assertTrue("test1@example.com" in queue_recipients)

		self.assertTrue(
			"This email was sent to test@example.com and copied to test1@example.com"
			in frappe.safe_decode(frappe.flags.sent_mail)
		)

	def test_expose(self):
		from frappe.utils import set_request
		from frappe.utils.verified_command import verify_request

		frappe.sendmail(
			recipients=["test@example.com"],
			cc=["test1@example.com"],
			sender="admin@example.com",
			reference_doctype="User",
			reference_name="Administrator",
			subject="Testing Email Queue",
			message="This is mail is queued!",
			unsubscribe_message="Unsubscribe",
			now=True,
		)
		frappe.db.after_commit.run()
		email_queue = frappe.db.sql("""select name from `tabEmail Queue` where status='Sent'""", as_dict=1)
		self.assertEqual(len(email_queue), 1)
		queue_recipients = [
			r.recipient
			for r in frappe.db.sql(
				"""select recipient from `tabEmail Queue Recipient`
			where status='Sent'""",
				as_dict=1,
			)
		]
		self.assertTrue("test@example.com" in queue_recipients)
		self.assertTrue("test1@example.com" in queue_recipients)

		message = frappe.db.sql(
			"""select message from `tabEmail Queue`
			where status='Sent'""",
			as_dict=1,
		)[0].message
		self.assertTrue("<!--recipient-->" in message)

		email_obj = email.message_from_string(frappe.safe_decode(frappe.flags.sent_mail))
		for part in email_obj.walk():
			content = part.get_payload(decode=True)

			if content:
				eol = "\r\n"

				query_string = re.search(
					r"(?<=/api/method/frappe.email.queue.unsubscribe\?).*(?=" + eol + ")", content.decode()
				).group(0)

				set_request(method="GET", query_string=query_string)
				self.assertTrue(verify_request())
				break

	def test_sender(self):
		def _patched_assertion(email_account, assertion):
			with patch.object(QueueBuilder, "get_outgoing_email_account", return_value=email_account):
				frappe.sendmail(
					recipients=["test1@example.com"],
					sender="sender@example.com",
					subject="Test Email Queue",
					message="This mail is queued!",
					now=True,
				)
				frappe.db.after_commit.run()
				email_queue_sender = frappe.db.get_value("Email Queue", {"status": "Sent"}, "sender")
				self.assertEqual(email_queue_sender, assertion)

		email_account = frappe.get_doc("Email Account", "_Test Email Account 1")
		email_account.default_outgoing = 1

		email_account.always_use_account_name_as_sender_name = 0
		email_account.always_use_account_email_id_as_sender = 0
		_patched_assertion(email_account, "sender@example.com")

		email_account.always_use_account_name_as_sender_name = 1
		_patched_assertion(email_account, "_Test Email Account 1 <sender@example.com>")

		email_account.always_use_account_name_as_sender_name = 0
		email_account.always_use_account_email_id_as_sender = 1
		_patched_assertion(email_account, "_Test Email Account 1 <test@example.com>")

		email_account.always_use_account_name_as_sender_name = 1
		_patched_assertion(email_account, "_Test Email Account 1 <test@example.com>")

	def test_sender_display_name_never_contains_email_address(self):
		from frappe.email.email_body import EMail

		def get_mail(sender, account_name="Support", use_account_email=1, use_account_name=0):
			email_account = frappe.get_doc("Email Account", "_Test Email Account 1")
			email_account.name = account_name
			email_account.email_id = "support@example.com"
			email_account.always_use_account_email_id_as_sender = use_account_email
			email_account.always_use_account_name_as_sender_name = use_account_name
			email_account.add_reply_to_header = 1
			email_account.add_x_original_from = 1
			mail = EMail(sender, ["test@example.com"], "Subject", email_account=email_account)
			mail.validate()
			return mail

		for sender, expected in (
			("jane@customer.example", "Support <support@example.com>"),
			('"jane@customer.example" <jane@customer.example>', "Support <support@example.com>"),
			("=?utf-8?q?jane=40customer.example?= <jane@customer.example>", "Support <support@example.com>"),
			(
				"=?utf-8?b?PT91dGYtOD9xP2phbmU9NDBjdXN0b21lci5leGFtcGxlPz0=?= <jane@customer.example>",
				"Support <support@example.com>",
			),
			("support@example.com", "Support <support@example.com>"),
			("Jane Doe <jane@customer.example>", "Jane Doe via Support <support@example.com>"),
			("John Doe <john@example.com>", "John Doe via Support <support@example.com>"),
			("Support <support@example.com>", "Support <support@example.com>"),
			("Jane Doe <SUPPORT@example.com>", "Jane Doe <support@example.com>"),
			('"Doe, Jane" <jane@customer.example>', '"Doe, Jane via Support" <support@example.com>'),
			('"Петров, Иван" <ivan@customer.example>', '"Петров, Иван via Support" <support@example.com>'),
			("山田太郎 <taro@customer.example>", "山田太郎 via Support <support@example.com>"),
			(
				"=?utf-8?b?5bGx55Sw5aSq6YOO?= <taro@customer.example>",
				"山田太郎 via Support <support@example.com>",
			),
			(
				"=?utf-8?q?Jane=0D=0AX-Injected=3A_yes?= <jane@customer.example>",
				'"Jane X-Injected: yes via Support" <support@example.com>',
			),
		):
			with self.subTest(sender=sender):
				self.assertEqual(get_mail(sender).sender, expected)

		address_named_account = "support@example.com"
		self.assertEqual(
			get_mail("jane@customer.example", address_named_account).sender, "support@example.com"
		)
		self.assertEqual(
			get_mail("Jane Doe <jane@customer.example>", address_named_account).sender, "support@example.com"
		)
		self.assertEqual(
			get_mail("Jane Doe <jane@customer.example>", address_named_account, 0, 1).sender,
			"jane@customer.example",
		)

		longest_name = "山" * (frappe.db.VARCHAR_LEN - len(" via Support <support@example.com>"))
		self.assertEqual(
			get_mail(f"{longest_name} <taro@customer.example>").sender,
			f"{longest_name} via Support <support@example.com>",
		)
		self.assertEqual(
			get_mail(f"{longest_name}山 <taro@customer.example>").sender, "Support <support@example.com>"
		)
		self.assertEqual(get_mail("jane@customer.example", "A" * 130).sender, "support@example.com")

		sender = "jane@customer.example"
		mail = get_mail(sender)
		self.assertEqual(mail.reply_to, sender)
		self.assertEqual(mail.msg_root["X-Original-From"], sender)
		self.assertEqual(get_mail(sender, use_account_email=0).sender, sender)
		self.assertEqual(
			get_mail("Jane Doe <jane@customer.example>", use_account_name=1).sender,
			"Support <support@example.com>",
		)

	def test_sender_display_name_is_never_an_email_address(self):
		email_account = frappe.get_doc("Email Account", "_Test Email Account 1")
		email_account.name = email_account.email_id
		email_account.always_use_account_email_id_as_sender = 0
		email_account.always_use_account_name_as_sender_name = 0

		for sender, expected in (
			(None, email_account.email_id),
			('"jane@customer.example" <jane@customer.example>', "jane@customer.example"),
			("=?utf-8?q?jane=40customer.example?= <jane@customer.example>", "jane@customer.example"),
			("Jane Doe <jane@customer.example>", "Jane Doe <jane@customer.example>"),
		):
			with (
				self.subTest(sender=sender),
				patch.object(QueueBuilder, "get_outgoing_email_account", return_value=email_account),
			):
				frappe.sendmail(
					recipients=["test1@example.com"],
					sender=sender,
					subject="Test Sender",
					message="Test Sender",
					now=True,
				)
				email_queue = frappe.get_last_doc("Email Queue")
				self.assertEqual(email_queue.sender, expected)
				self.assertEqual(email.message_from_string(email_queue.message)["From"], expected)

		from frappe.email.email_body import EMail

		mail = EMail(
			"jane@customer.example, john@customer.example",
			["test@example.com"],
			"Subject",
			email_account=email_account,
		)
		self.assertRaises(frappe.InvalidEmailAddressError, mail.validate)

	def test_sendmail_sends_to_the_email_of_a_user_id(self):
		from frappe.core.doctype.user.test_user import test_user

		with test_user(roles=[], generated_id=True) as user:
			email_queue = frappe.sendmail(recipients=[user.name], subject="Testing", message="Hello")

		self.assertEqual([r.recipient for r in email_queue.recipients], [user.email])

	def test_sendmail_sends_to_an_old_email_that_is_a_user_id_as_given(self):
		from frappe.core.doctype.user.test_user import test_user

		with test_user(roles=[], email_as_id=True) as user:
			frappe.db.set_value("User", user.name, "email", "_test_new_email@example.com")
			email_queue = frappe.sendmail(
				recipients=[user.name], subject="Testing", message="Hello", map_user_ids=False
			)

		self.assertEqual([r.recipient for r in email_queue.recipients], [user.name])

	def test_sendmail_sends_from_the_email_of_a_user_id(self):
		from frappe.core.doctype.user.test_user import test_user

		with test_user(roles=[], generated_id=True) as user:
			email_queue = frappe.sendmail(
				recipients=["test@example.com"], sender=user.name, subject="Testing", message="Hello"
			)

		self.assertEqual(email_queue.sender, user.email)

	def test_sendmail_as_a_standard_user_sends_from_the_outgoing_account(self):
		from frappe.email.doctype.email_account.email_account import EmailAccount

		for sender in frappe.STANDARD_USERS:
			with self.subTest(sender=sender):
				email_queue = frappe.sendmail(
					recipients=["test@example.com"], sender=sender, subject="Testing", message="Hello"
				)
				self.assertEqual(email_queue.sender, EmailAccount.find_outgoing().default_sender)

	def test_unsubscribe(self):
		from frappe.email.queue import unsubscribe

		unsubscribe(doctype="User", name="Administrator", email="test@example.com")
		self.assertTrue(
			frappe.db.get_value(
				"Email Unsubscribe",
				{"reference_doctype": "User", "reference_name": "Administrator", "email": "test@example.com"},
			)
		)

		builder = QueueBuilder(
			recipients=["test@example.com", "test1@example.com"],
			sender="admin@example.com",
			reference_doctype="User",
			reference_name="Administrator",
			subject="Testing Email Queue",
			message="This is mail is queued!",
			unsubscribe_message="Unsubscribe",
		)

		# don't send right now
		builder.process()

		email_queue = frappe.db.get_value("Email Queue", {"status": "Not Sent"})
		queue_recipients = [
			r.recipient
			for r in frappe.db.sql(
				"""select recipient from `tabEmail Queue Recipient`
			where status='Not Sent'""",
				as_dict=1,
			)
		]
		self.assertFalse("test@example.com" in queue_recipients)
		self.assertTrue("test1@example.com" in queue_recipients)
		self.assertEqual(len(queue_recipients), 1)

		frappe.get_doc("Email Queue", email_queue).send()
		self.assertTrue("Unsubscribe" in frappe.safe_decode(frappe.flags.sent_mail))

	def test_unsubscribe_link_hides_recipient(self):
		from urllib.parse import parse_qs

		from frappe.email.queue import get_unsubcribed_url, unsubscribe
		from frappe.utils import set_request
		from frappe.utils.verified_command import verify_request

		self.addCleanup(setattr, frappe.local, "request", None)
		QueueBuilder(
			recipients=["test@example.com"],
			sender="admin@example.com",
			reference_doctype="User",
			reference_name="Administrator",
			subject="Testing Email Queue",
			message="This is mail is queued!",
			unsubscribe_message="Unsubscribe",
		).process()
		frappe.get_last_doc("Email Queue").send()

		email_obj = email.message_from_string(frappe.safe_decode(frappe.flags.sent_mail))
		html = next(part for part in email_obj.walk() if part.get_content_type() == "text/html")
		query_string = re.search(
			r'/api/method/frappe.email.queue.unsubscribe\?([^"]+)"', html.get_payload(decode=True).decode()
		).group(1)
		self.assertNotIn("example.com", query_string)

		set_request(method="GET", query_string=query_string)
		self.assertTrue(verify_request())
		params = parse_qs(query_string)
		unsubscribe(doctype=params["doctype"][0], name=params["name"][0], token=params["token"][0])
		self.assertTrue(
			frappe.db.exists(
				"Email Unsubscribe",
				{"reference_doctype": "User", "reference_name": "Administrator", "email": "test@example.com"},
			)
		)

		set_request(method="GET", query_string=query_string.replace("token=", "token=A"))
		self.assertFalse(verify_request())
		self.assertRaises(
			frappe.ValidationError, unsubscribe, doctype="User", name="Administrator", token="x"
		)

		custom_url = get_unsubcribed_url("User", "Administrator", "test@example.com", "/unsubscribe", None)
		self.assertIn("email=test%40example.com", custom_url)

	def test_invalid_domain_recipients_are_dropped(self):
		email_queue = QueueBuilder(
			recipients=["test1@example.com", "Admin <admin@frappe.invalid>"],
			sender="admin@example.com",
			subject="Testing Email Queue",
			message="This is mail is queued!",
		).process()

		self.assertEqual([r.recipient for r in email_queue.recipients], ["test1@example.com"])

	def test_unsubscribe_recipient_with_display_name(self):
		for address in ("test@example.com", "Old Name <test2@example.com>"):
			frappe.get_doc(
				{"doctype": "Email Unsubscribe", "email": address, "global_unsubscribe": 1}
			).insert()

		builder = QueueBuilder(
			recipients=["Test User <test@example.com>", "test2@example.com", "test1@example.com"],
			sender="admin@example.com",
			subject="Testing Email Queue",
			message="This is mail is queued!",
		)

		self.assertEqual(builder.final_recipients(), ["test1@example.com"])

	def test_read_tracker_in_queued_email(self):
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("test@example.com")

		QueueBuilder(
			recipients=["test1@example.com"],
			sender="admin@example.com",
			subject="Testing Email Queue",
			message="This is mail is queued!",
			email_read_tracker_url="/api/method/frappe.ping",
		).process()

		frappe.get_last_doc("Email Queue").send()

		email_obj = email.message_from_string(frappe.safe_decode(frappe.flags.sent_mail))
		html = next(part for part in email_obj.walk() if part.get_content_type() == "text/html")
		self.assertIn("/api/method/frappe.ping?", html.get_payload(decode=True).decode())

	def test_image_parsing(self):
		import re

		email_account = frappe.get_doc("Email Account", "_Test Email Account 1")

		frappe.db.delete("Communication", {"sender": "sukh@yyy.com"})

		with open(frappe.get_app_path("frappe", "tests", "data", "email_with_image.txt")) as raw:
			messages = {
				'"INBOX"': {"latest_messages": [raw.read()], "seen_status": {2: "UNSEEN"}, "uid_list": [2]}
			}

			email_account = frappe.get_doc("Email Account", "_Test Email Account 1")
			changed_flag = False
			if not email_account.enable_incoming:
				email_account.enable_incoming = True
				changed_flag = True
			mails = test_email_account.TestEmailAccount.mocked_get_inbound_mails(email_account, messages)

			# TODO: fix this flaky test! - 'IndexError: list index out of range' for `.process()` line
			if not mails:
				raise self.skipTest("No inbound mails found / Email Account wasn't patched properly")

			communication = mails[0].process()

		self.assertTrue(
			re.search("""<img[^>]*src=["']/private/files/rtco1.png[^>]*>""", communication.content)
		)
		self.assertTrue(
			re.search("""<img[^>]*src=["']/private/files/rtco2.png[^>]*>""", communication.content)
		)

		if changed_flag:
			email_account.enable_incoming = False

	def test_impersonation_alert_queue(self):
		"""Verifies that impersonation alerts are sent as mail too"""
		from frappe.core.doctype.user.user import impersonate

		target_user = "testimpersonate@example.com"
		frappe.db.delete("Email Queue Recipient", {"recipient": target_user})  # sanity
		if not (user := get_user_by_email(target_user)):
			user = (
				frappe.get_doc(
					{"doctype": "User", "email": target_user, "first_name": "Target", "enabled": 1}
				)
				.insert(ignore_permissions=True)
				.name
			)

		with (
			patch("frappe.sendmail") as mocked_sendmail,
			patch("frappe.local.login_manager", create=True) as mocked_lm,
		):
			with patch("frappe.db.exists", return_value=True):
				reason = "Testing Security Alert"
				impersonate(user=user, reason=reason)

				self.assertTrue(mocked_sendmail.called)
				_, kwargs = mocked_sendmail.call_args
				self.assertIn(target_user, kwargs.get("recipients"))
				self.assertIn(reason, kwargs.get("content"))
				mocked_lm.impersonate.assert_called_with(user)

		# Cleanup
		frappe.db.delete("User", {"email": target_user})


class TestVerifiedRequests(IntegrationTestCase):
	def test_round_trip(self):
		from frappe.utils import set_request
		from frappe.utils.verified_command import get_signed_params, verify_request

		test_cases = [{"xyz": "abc"}, {"email": "a@b.com", "user": "xyz"}]

		for params in test_cases:
			signed_url = get_signed_params(params)
			set_request(method="GET", query_string=signed_url)
			self.assertTrue(verify_request())
		frappe.local.request = None


@requires_test_service(TestService.SMTP_SERVER)
class TestEmailIntegrationTest(IntegrationTestCase):
	"""Sends email to local SMTP server and verifies correctness.

	SMTP4Dev runs as a service in unit test CI job.
	If you need to run this test locally, you must setup SMTP4dev locally.

	WARNING: SMTP4dev doesn't have stable API, it can break anytime.
	"""

	SMTP4DEV_WEB = "http://localhost:3000"

	def setUp(self) -> None:
		# Frappe code is configured to not attempting sending emails during test.
		frappe.flags.testing_email = True
		requests.delete(f"{self.SMTP4DEV_WEB}/api/Messages/*")
		return super().setUp()

	def tearDown(self) -> None:
		frappe.flags.testing_email = False
		return super().tearDown()

	@classmethod
	def get_last_sent_emails(cls):
		return requests.get(f"{cls.SMTP4DEV_WEB}/api/Messages").json().get("results")

	@classmethod
	def get_message(cls, message_id):
		return requests.get(f"{cls.SMTP4DEV_WEB}/api/Messages/{message_id}").json()

	def test_send_email(self):
		sender = "a@example.io"
		recipients = "b@example.io,c@example.io"
		subject = "checking if email works"
		content = "is email working?"

		email = frappe.sendmail(
			sender=sender, recipients=recipients, subject=subject, content=content, now=True
		)
		frappe.db.commit()
		self.addCleanup(delete_committed_docs, "Email Queue", email.name)
		email.reload()
		self.assertEqual(email.sender, sender)
		self.assertEqual(len(email.recipients), 2)
		self.assertEqual(email.status, "Sent")

		sent_mails = self.get_last_sent_emails()
		self.assertEqual(len(sent_mails), 2)

		for sent_mail in sent_mails:
			self.assertEqual(sent_mail["from"], sender)
			self.assertEqual(sent_mail["subject"], subject)
		self.assertSetEqual(set(recipients.split(",")), {m["to"][0] for m in sent_mails})

	@IntegrationTestCase.change_settings("System Settings", store_attached_pdf_document=1, commit=True)
	def test_store_attachments(self):
		""" "attach print" feature just tells email queue which document to attach, this is not
		actually stored unless system setting says so."""
		self.addCleanup(delete_sent_mail, self.enterContext(recording_inserts(*SENT_MAIL)))
		name = make(
			sender="test_sender@example.com",
			recipients="test_recipient@example.com,test_recipient2@example.com",
			content="test mail 001",
			subject="test-mail-002",
			doctype="Email Account",
			name="_Test Email Account 1",
			print_format="Standard",
			send_email=True,
			now=True,
		).get("name")
		frappe.db.commit()

		communication = frappe.get_doc("Communication", name)

		attachments = get_attachments(communication.doctype, communication.name)
		self.assertEqual(len(attachments), 1)

		file = frappe.get_doc("File", attachments[0].name)
		self.assertGreater(file.file_size, 1000)
		self.assertIn("pdf", file.file_name.lower())
		sent_mails = self.get_last_sent_emails()
		self.assertEqual(len(sent_mails), 2)

		for mail in sent_mails:
			email_content = self.get_message(mail["id"])

			attachment_found = False
			for part in email_content["parts"]:
				for child_part in part["childParts"]:
					if child_part["isAttachment"]:
						attachment_found = True
						self.assertIn("pdf", child_part["name"])
						break

			if not attachment_found:
				self.fail("Attachment not found", email_content)


SENT_MAIL = ("Email Queue", "Communication", "Document Share Key")


def delete_sent_mail(sent):
	"""Delete the mail a test sent, with its attachments and share keys."""
	for doctype in SENT_MAIL:
		delete_committed_docs(doctype, *sent[doctype])
