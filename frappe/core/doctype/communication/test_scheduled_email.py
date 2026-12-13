import frappe
from frappe.core.doctype.communication.email import make
from frappe.core.doctype.communication.scheduled_email import (
	cancel_scheduled_email,
	send_scheduled_email_now,
)
from frappe.tests import IntegrationTestCase
from frappe.tests.utils import delete_committed_docs, delete_docs_if_committed
from frappe.utils import add_days, get_datetime, now_datetime


class TestScheduledEmail(IntegrationTestCase):
	def setUp(self):
		# CI sends through the site config's mail server; a site without one needs an account
		if not frappe.conf.mail_server and not frappe.db.exists("Email Account", {"default_outgoing": 1}):
			frappe.get_doc(
				{
					"doctype": "Email Account",
					"email_account_name": "_Test Scheduled Email",
					"email_id": "scheduled-email@example.com",
					"enable_outgoing": 1,
					"default_outgoing": 1,
					"no_smtp_authentication": 1,
					"smtp_server": "localhost",
				}
			).insert(ignore_permissions=True)
		self.todo = frappe.get_doc({"doctype": "ToDo", "description": "Scheduled email"}).insert()

	def tearDown(self):
		frappe.set_user("Administrator")
		# the outgoing account is cached per process, and a rollback does not clear it
		frappe.local.outgoing_email_account = {}

	def schedule(self, **fields):
		return make(
			doctype="ToDo",
			name=self.todo.name,
			subject="Following up",
			content="<p>Hi, following up on our call.</p>",
			recipients="scheduled@example.com",
			cc="cc@example.com",
			send_email=1,
			send_after=add_days(now_datetime(), 1),
			**fields,
		)["name"]

	def test_cancel_deletes_the_email_and_returns_a_draft(self):
		name = self.schedule()
		self.assertEqual(frappe.db.get_value("Communication", name, "delivery_status"), "Scheduled")

		draft = cancel_scheduled_email(name)

		self.assertFalse(frappe.db.exists("Communication", name))
		self.assertFalse(frappe.db.exists("Email Queue", {"communication": name}))
		self.assertEqual(draft["subject"], "Following up")
		self.assertEqual(draft["recipients"], "scheduled@example.com")
		self.assertEqual(draft["cc"], "cc@example.com")
		self.assertIn("following up on our call", draft["content"])
		self.assertEqual(draft["attachments"], [])

	def test_cancelled_reply_keeps_the_email_it_replies_to(self):
		received = make(
			doctype="ToDo",
			name=self.todo.name,
			subject="Your trial",
			content="<p>Can we see a demo?</p>",
			recipients="scheduled@example.com",
			send_email=1,
		)["name"]

		draft = cancel_scheduled_email(self.schedule(in_reply_to=received))

		self.assertEqual(draft["in_reply_to"], received)

	def test_refuses_an_email_already_sending(self):
		name = self.schedule()
		frappe.db.set_value("Email Queue", {"communication": name}, "status", "Sending")

		for action in (cancel_scheduled_email, send_scheduled_email_now):
			with self.assertRaises(frappe.ValidationError):
				action(name)
		self.assertTrue(frappe.db.exists("Communication", name))

	def test_refuses_an_email_no_longer_scheduled(self):
		name = self.schedule()
		frappe.db.set_value("Communication", name, "delivery_status", "Sent")

		with self.assertRaises(frappe.ValidationError):
			cancel_scheduled_email(name)

	def test_only_the_user_who_scheduled_it(self):
		name = self.schedule()
		frappe.db.set_value("Communication", name, "owner", "someone-else@example.com")

		for action in (cancel_scheduled_email, send_scheduled_email_now):
			with self.assertRaises(frappe.PermissionError):
				action(name)
		self.assertTrue(frappe.db.exists("Communication", name))

	def test_owner_without_email_queue_access_can_cancel(self):
		name = self.schedule()
		queue = frappe.db.get_value("Email Queue", {"communication": name})
		user = frappe.get_doc(
			{
				"doctype": "User",
				"email": "scheduled-email-owner@example.com",
				"first_name": "Owner",
				"send_welcome_email": 0,
			}
		).insert(ignore_permissions=True)
		frappe.db.set_value("Communication", name, "owner", user.name)

		frappe.set_user(user.name)
		cancel_scheduled_email(name)

		self.assertFalse(frappe.db.exists("Email Queue", queue))
		self.assertFalse(frappe.db.exists("Email Queue Recipient", {"parent": queue}))

	def test_send_now_clears_the_schedule_and_dates_by_send_time(self):
		name = self.schedule()
		frappe.db.set_value("Communication", name, "communication_date", "2026-01-01 10:00:00")
		# sending commits the email, its queue and the ToDo it is about
		self.addCleanup(delete_sent_email, name, self.todo.name)

		send_scheduled_email_now(name)

		communication = frappe.db.get_value(
			"Communication", name, ["send_after", "delivery_status", "communication_date"], as_dict=True
		)
		self.assertIsNone(communication.send_after)
		self.assertNotEqual(communication.delivery_status, "Scheduled")
		self.assertGreater(communication.communication_date, get_datetime("2026-01-01 10:00:00"))
		self.assertIsNone(frappe.db.get_value("Email Queue", {"communication": name}, "send_after"))

	def test_dated_by_send_time_once_sent(self):
		name = self.schedule()
		written = frappe.db.get_value("Communication", name, "communication_date")
		frappe.db.set_value("Communication", name, "send_after", add_days(written, -1))
		frappe.db.set_value("Communication", name, "communication_date", add_days(written, -2))
		frappe.db.set_value("Email Queue", {"communication": name}, "status", "Sent")

		frappe.get_doc("Communication", name).set_delivery_status()

		self.assertGreaterEqual(frappe.db.get_value("Communication", name, "communication_date"), written)

	def test_writes_take_post_only(self):
		for action in (cancel_scheduled_email, send_scheduled_email_now):
			self.assertEqual(list(frappe.allowed_http_methods_for_whitelisted_func[action]), ["POST"])


def delete_sent_email(communication, todo):
	frappe.db.rollback()
	delete_committed_docs(
		"Email Queue", *frappe.get_all("Email Queue", {"communication": communication}, pluck="name")
	)
	delete_committed_docs("Communication", communication)
	delete_committed_docs("ToDo", todo)
	# setUp's account, on a site without a mail server
	delete_docs_if_committed("Email Account", "_Test Scheduled Email")
