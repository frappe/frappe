import logging
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils.background_jobs import execute_job
from frappe.utils.error import log_error, log_error_snapshot


class RecordCollector(logging.Handler):
	def __init__(self):
		super().__init__()
		self.records = []

	def emit(self, record):
		self.records.append(record)


def fail_with_kwargs(secret=None):
	raise ValueError("job failed")


class TestFailureRecords(IntegrationTestCase):
	def setUp(self):
		self.collector = RecordCollector()
		self.logger = frappe.logger("frappe.error")
		self.logger.addHandler(self.collector)
		self.addCleanup(self.logger.removeHandler, self.collector)

	def run_job(self):
		return execute_job(
			frappe.local.site,
			"frappe.tests.test_failure_records.fail_with_kwargs",
			None,
			"failing",
			{"secret": "job-secret-value"},
			is_async=False,
		)

	def test_request_failure_emits_one_record(self):
		frappe.local.request = frappe._dict(method="POST", path="/api/method/foo")
		self.addCleanup(setattr, frappe.local, "form_dict", frappe.local.form_dict)
		frappe.local.form_dict = frappe._dict(password="form-secret-value")
		self.addCleanup(delattr, frappe.local, "request")
		try:
			raise ValueError("request failed")
		except ValueError as e:
			exception = e

		with (
			patch("frappe.utils.error.log_failure_records", "1"),
			patch("frappe.utils.error.log_error", wraps=log_error) as error_logger,
		):
			log_error_snapshot(exception)

		self.assertEqual(len(self.collector.records), 1)
		record = self.collector.records[0]
		self.assertEqual(record.levelno, logging.ERROR)
		self.assertEqual(record.exception_type, "ValueError")
		self.assertEqual(
			record.context, {"type": "request", "http_method": "POST", "path": "/api/method/foo"}
		)
		self.assertIsNotNone(record.exc_info)
		self.assertIn("ValueError in request POST /api/method/foo", record.getMessage())
		self.assertNotIn("form-secret-value", f"{record.getMessage()}{record.__dict__}")
		error_logger.assert_called_once()

	def test_job_failure_emits_one_record(self):
		with (
			patch("frappe.utils.error.log_failure_records", "1"),
			patch("frappe.log_error", wraps=log_error) as error_logger,
			self.assertRaises(ValueError),
		):
			self.run_job()

		self.assertEqual(len(self.collector.records), 1)
		record = self.collector.records[0]
		self.assertEqual(record.context["type"], "job")
		self.assertEqual(record.context["job_method"], "frappe.tests.test_failure_records.fail_with_kwargs")
		self.assertNotIn("job-secret-value", f"{record.getMessage()}{record.__dict__}")
		error_logger.assert_called_once()

	def test_logging_failure_does_not_replace_job_exception(self):
		with (
			patch("frappe.utils.error.log_failure_records", "1"),
			patch("frappe.utils.error.log_failure_record", side_effect=RuntimeError("logging broke")),
			self.assertRaises(ValueError),
		):
			self.run_job()

	def test_option_off_emits_no_record(self):
		with patch("frappe.utils.error.log_failure_records", None), self.assertRaises(ValueError):
			self.run_job()
		self.assertEqual(self.collector.records, [])
