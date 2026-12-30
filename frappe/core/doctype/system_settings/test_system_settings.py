# Copyright (c) 2017, Frappe Technologies and Contributors
# License: MIT. See LICENSE
from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase, change_settings


class TestSystemSettings(FrappeTestCase):
	def test_submission_queue_timeout_cannot_be_more_than_one_hour(self):
		with self.set_user("test@example.com"):
			settings = frappe.get_doc("System Settings")
			settings.submission_queue_timeout = 3601
			self.assertRaises(frappe.ValidationError, settings.save)

	@change_settings("System Settings", {"submission_queue_timeout": 3600})
	def test_submission_queue_uses_submission_queue_timeout(self):
		from frappe.core.doctype.submission_queue.submission_queue import queue_submission

		with self.set_user("test@example.com"):
			todo = frappe.get_doc({"doctype": "ToDo", "description": "Submission Queue Timeout"}).insert()
			self.addCleanup(todo.unlock)
			with patch("frappe.utils.background_jobs.enqueue") as enqueue:
				queue_submission(todo, "submit", alert=False)

		self.assertEqual(enqueue.call_args.kwargs["timeout"], 3600)
