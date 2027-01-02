# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and Contributors
# License: MIT. See LICENSE

import io
import json
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import logger as logger_module
from frappe.utils.logger import get_logger


class TestJSONLogging(IntegrationTestCase):
	def get_json_logger(self, name, **kwargs):
		logger = get_logger(name, stream_only=True, **kwargs)
		logger_name = f"{name}-{frappe.local.site}"
		self.addCleanup(frappe.loggers.pop, logger_name, None)

		stream = io.StringIO()
		logger.handlers[0].setStream(stream)
		self.addCleanup(logger.handlers.clear)
		return logger, stream

	def read_records(self, stream):
		return [json.loads(line) for line in stream.getvalue().splitlines()]

	def test_exception_is_one_json_line(self):
		with patch.object(logger_module, "json_logging", True):
			logger, stream = self.get_json_logger("test_json_logger_exception")
			try:
				raise ValueError("boom")
			except ValueError:
				logger.exception("first line\nsecond line")

		(record,) = self.read_records(stream)
		self.assertEqual(record["level"], "ERROR")
		self.assertEqual(record["logger"], "test_json_logger_exception")
		self.assertEqual(record["message"], "first line\nsecond line")
		self.assertEqual(record["site"], frappe.local.site)
		self.assertIn("timestamp", record)
		self.assertIn("Traceback", record["exception"])

	def test_stack_info_becomes_field(self):
		with patch.object(logger_module, "json_logging", True):
			logger, stream = self.get_json_logger("test_json_logger_stack")
			logger.error("hello", stack_info=True)

		(record,) = self.read_records(stream)
		self.assertIn("test_stack_info_becomes_field", record["stack"])

	def test_form_dict_is_opt_in(self):
		self.addCleanup(setattr, frappe.local, "form_dict", frappe.local.form_dict)
		frappe.local.form_dict = frappe._dict(cmd="ping", password="hunter2")

		with patch.object(logger_module, "json_logging", True):
			logger, stream = self.get_json_logger("test_json_logger_no_form", with_more_info=True)
			logger.error("hello")
		(record,) = self.read_records(stream)
		self.assertNotIn("form_dict", record)
		self.assertEqual(record["message"], "hello")

		with (
			patch.object(logger_module, "json_logging", True),
			patch.object(logger_module, "log_form_dict", "1"),
		):
			logger, stream = self.get_json_logger("test_json_logger_form", with_more_info=True)
			logger.error("hello")
		(record,) = self.read_records(stream)
		self.assertEqual(record["form_dict"], {"cmd": "ping", "password": "********"})
		self.assertEqual(record["message"], "hello")

	def test_extra_becomes_field(self):
		with patch.object(logger_module, "json_logging", True):
			logger, stream = self.get_json_logger("test_json_logger_extra")
			logger.error("hello", extra={"request_id": "abc"})

		(record,) = self.read_records(stream)
		self.assertEqual(record["request_id"], "abc")
