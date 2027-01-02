import json
from unittest.mock import MagicMock, patch

import frappe
from frappe.integrations.frappe_providers import trial_feedback
from frappe.integrations.frappe_providers.trial_feedback import (
	OUTBOX_SERVICE,
	retry_pending_feedback,
	send_feedback,
	submit_trial_feedback,
)
from frappe.tests import IntegrationTestCase
from frappe.utils import add_to_date, now_datetime

PILOT_CONF = {"pilot_endpoint": "https://pilot.example.test", "pilot_auth_token": "t"}
SUBMISSION = "a1b2c3d4e5f6a7b8c9d0"


def outbox() -> list:
	return frappe.get_all(
		"Integration Request",
		filters={"integration_request_service": OUTBOX_SERVICE, "status": "Queued"},
		fields=["name", "data"],
	)


def queue_in_outbox(minutes_ago: int = 0) -> str:
	feedback = {
		"submission_id": SUBMISSION,
		"app": "frappe",
		"email": "owner@acme.test",
		"full_name": "Ada Owner",
		"reasons": ["Pricing is not clear"],
		"note": "Call me",
		"contact_requested": True,
	}
	request = frappe.get_doc(
		{
			"doctype": "Integration Request",
			"integration_request_service": OUTBOX_SERVICE,
			"status": "Queued",
			"data": json.dumps(feedback),
		}
	).insert(ignore_permissions=True)
	created = add_to_date(now_datetime(), minutes=-minutes_ago)
	frappe.db.set_value("Integration Request", request.name, "creation", created, update_modified=False)
	return request.name


def status(name: str) -> str:
	return frappe.db.get_value("Integration Request", name, "status")


class TestSubmitTrialFeedback(IntegrationTestCase):
	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()

	def test_refuses_a_site_outside_frappe_cloud_v2(self):
		with patch.dict(frappe.conf, {"pilot_endpoint": None, "pilot_auth_token": None}):
			self.assertRaises(frappe.PermissionError, submit_trial_feedback, "frappe", ["Pricing"], "")

	def test_refuses_a_user_who_is_not_a_system_manager(self):
		frappe.set_user("Guest")
		with patch.dict(frappe.conf, PILOT_CONF):
			self.assertRaises(frappe.PermissionError, submit_trial_feedback, "frappe", [], "")

	def test_refuses_an_app_that_is_not_installed(self):
		with patch.dict(frappe.conf, PILOT_CONF):
			self.assertRaises(frappe.ValidationError, submit_trial_feedback, "not_an_app", [], "")

	def test_saves_the_feedback_in_the_outbox_before_queueing_it(self):
		saved_before_enqueue = []
		with (
			patch.dict(frappe.conf, PILOT_CONF),
			patch.object(trial_feedback.frappe, "enqueue") as enqueue,
		):
			enqueue.side_effect = lambda *args, **kwargs: saved_before_enqueue.append(bool(outbox()))
			submit_trial_feedback("frappe", ["Pricing is not clear"], "Call me", True)

		[row] = outbox()
		feedback = json.loads(row.data)
		self.assertEqual(saved_before_enqueue, [True])
		self.assertEqual(
			enqueue.call_args.args[0], "frappe.integrations.frappe_providers.trial_feedback.send_feedback"
		)
		self.assertEqual(enqueue.call_args.kwargs["request"], row.name)
		self.assertEqual(feedback["app"], "frappe")
		self.assertEqual((feedback["reasons"], feedback["note"]), (["Pricing is not clear"], "Call me"))
		self.assertTrue(feedback["contact_requested"])
		self.assertRegex(feedback["submission_id"], r"^[a-z0-9]{20}$")


class TestSendTrialFeedback(IntegrationTestCase):
	def setUp(self):
		self.client = MagicMock()
		self.client.post.return_value = {"token": "signed"}
		self.client.site_path.side_effect = lambda path: f"sites/acme/{path}"
		self.enterContext(patch.object(trial_feedback, "PilotClient", return_value=self.client))
		self.enterContext(
			patch.dict(frappe.conf, {**PILOT_CONF, "trial_feedback_crm_url": "https://sales.example.test"})
		)
		self.post = self.enterContext(patch.object(trial_feedback.requests, "post"))
		self.answer(200, {"message": {"request": "IR-0001"}})

	def tearDown(self):
		frappe.db.rollback()

	def answer(self, status_code: int, body: dict):
		self.post.return_value = MagicMock(status_code=status_code, json=MagicMock(return_value=body))

	def test_sends_central_token_and_feedback_to_the_sales_crm(self):
		name = queue_in_outbox()
		send_feedback(name)

		self.client.post.assert_called_once_with(
			"sites/acme/central/central.api.pilot.get_team_identity_token",
			{"audience": "https://sales.example.test"},
		)
		url, body = self.post.call_args.args[0], self.post.call_args.kwargs["json"]
		self.assertEqual(
			url, "https://sales.example.test/api/method/crm.api.trial_feedback.receive_trial_feedback"
		)
		self.assertEqual(
			(body["token"], body["submission_id"], body["app"]), ("signed", SUBMISSION, "frappe")
		)
		self.assertFalse(self.post.call_args.kwargs["allow_redirects"])
		self.assertEqual(status(name), "Completed")

	def test_keeps_feedback_queued_when_delivery_fails(self):
		self.post.side_effect = trial_feedback.requests.ConnectionError
		name = queue_in_outbox()
		send_feedback(name)

		self.assertEqual(status(name), "Queued")

	def test_does_not_count_a_redirect_as_delivered(self):
		self.answer(302, {})
		name = queue_in_outbox()
		send_feedback(name)

		self.assertEqual(status(name), "Queued")

	def test_does_not_count_an_answer_without_a_request_as_delivered(self):
		self.answer(200, {"message": {}})
		name = queue_in_outbox()
		send_feedback(name)

		self.assertEqual(status(name), "Queued")

	def test_retry_delivers_pending_feedback(self):
		name = queue_in_outbox(minutes_ago=15)
		retry_pending_feedback()

		self.assertEqual(self.post.call_count, 1)
		self.assertEqual(status(name), "Completed")

	def test_retry_leaves_feedback_whose_first_send_may_still_be_running(self):
		name = queue_in_outbox(minutes_ago=2)
		retry_pending_feedback()

		self.post.assert_not_called()
		self.assertEqual(status(name), "Queued")

	def test_retry_does_nothing_off_frappe_cloud_v2(self):
		name = queue_in_outbox(minutes_ago=15)
		with patch.dict(frappe.conf, {"pilot_endpoint": None, "pilot_auth_token": None}):
			retry_pending_feedback()

		self.post.assert_not_called()
		self.assertEqual(status(name), "Queued")

	def test_retry_gives_up_on_feedback_over_a_day_old(self):
		name = queue_in_outbox(minutes_ago=25 * 60)
		retry_pending_feedback()

		self.post.assert_not_called()
		self.assertEqual(status(name), "Cancelled")
