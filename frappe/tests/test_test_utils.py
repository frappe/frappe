import logging
import time
from datetime import timedelta
from unittest import TestResult

import frappe
from frappe.tests import IntegrationTestCase
from frappe.tests.utils.generators import get_missing_records_doctypes, get_modules
from frappe.utils.data import now_datetime


class TestTestUtils(IntegrationTestCase):
	SHOW_TRANSACTION_COMMIT_WARNINGS = True

	def test_document_assertions(self):
		currency = frappe.new_doc("Currency")
		currency.currency_name = "STONKS"
		currency.smallest_currency_fraction_value = 0.420_001
		currency.save()

		self.assertDocumentEqual(currency.as_dict(), currency)

	def test_rollback_runs_when_teardown_skips_super(self):
		description = f"rollback {frappe.generate_hash()}"

		class SkipsSuperTearDown(IntegrationTestCase):
			def runTest(self):
				frappe.get_doc(doctype="ToDo", description=description).insert()

			def tearDown(self):
				pass

		self.assertTrue(SkipsSuperTearDown().run(TestResult()).wasSuccessful())
		self.assertFalse(frappe.db.exists("ToDo", {"description": description}))

	def test_rollback_undoes_writes_made_before_a_nested_test(self):
		description = f"rollback {frappe.generate_hash()}"

		class Inner(IntegrationTestCase):
			def runTest(self):
				frappe.get_doc(doctype="ToDo", description=f"{description} inner").insert()

		class Outer(IntegrationTestCase):
			def runTest(self):
				frappe.get_doc(doctype="ToDo", description=description).insert()
				self.assertTrue(Inner().run(TestResult()).wasSuccessful())
				self.assertTrue(frappe.db.exists("ToDo", {"description": description}))

		self.assertTrue(Outer().run(TestResult()).wasSuccessful())
		self.assertFalse(frappe.db.exists("ToDo", {"description": ("like", f"{description}%")}))

	def test_rollback_clears_caches_when_a_clear_was_queued_before_the_test(self):
		todo = frappe.get_doc(doctype="ToDo", description="before").insert()

		class ChangesCachedDoc(IntegrationTestCase):
			def runTest(self):
				todo.db_set("description", "changed")
				frappe.get_cached_doc("ToDo", todo.name)

		# the insert queued the cache clear, and the change inside the test reuses it
		self.assertTrue(ChangesCachedDoc().run(TestResult()).wasSuccessful())
		self.assertEqual(frappe.get_cached_doc("ToDo", todo.name).description, "before")

	def test_rollback_drops_the_webhooks_a_test_queued(self):
		from frappe.integrations.doctype.webhook import _add_webhook_to_queue

		class QueuesWebhook(IntegrationTestCase):
			def runTest(self):
				_add_webhook_to_queue(frappe._dict(name="webhook"), frappe._dict(name="doc"))

		self.assertTrue(QueuesWebhook().run(TestResult()).wasSuccessful())
		# the flush is queued only when the queue is empty, so a queue left behind is never sent
		self.assertFalse(getattr(frappe.local, "_webhook_queue", None))

	def test_thread_locals(self):
		frappe.flags.temp_flag_to_be_discarded = True

	def test_temp_setting_changes(self):
		current_setting = frappe.get_system_settings("logout_on_password_reset")

		with IntegrationTestCase.change_settings(
			"System Settings", {"logout_on_password_reset": int(not current_setting)}
		):
			updated_settings = frappe.get_single_value("System Settings", "logout_on_password_reset")
			self.assertNotEqual(current_setting, updated_settings)

		restored_settings = frappe.get_single_value("System Settings", "logout_on_password_reset")
		self.assertEqual(current_setting, restored_settings)

	def test_time_freezing(self):
		now = now_datetime()

		tomorrow = now + timedelta(days=1)
		with self.freeze_time(tomorrow):
			self.assertEqual(now_datetime(), tomorrow)

	def test_outer_timeout_fires_after_inner_timeout_exits(self):
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("test@example.com")

		with self.assertRaisesRegex(Exception, "outer timed out"):
			with self.timeout_context(1, "outer timed out"):
				with self.timeout_context(5):
					pass
				time.sleep(2)

	def test_outer_timeout_fires_inside_longer_inner_timeout(self):
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("test@example.com")

		with self.assertRaisesRegex(Exception, "Operation timed out"):
			with self.timeout_context(1):
				with self.timeout_context(5):
					time.sleep(2)

	def test_get_modules_returns_none_for_missing_doctype(self):
		"""DocTypes from uninstalled apps should resolve to (None, None) instead of raising."""
		get_modules.cache_clear()
		try:
			module, test_module = get_modules("Definitely Not A Real DocType")
		finally:
			get_modules.cache_clear()
		self.assertIsNone(module)
		self.assertIsNone(test_module)

	def test_get_missing_records_doctypes_skips_missing_doctype(self):
		"""Missing link targets should be skipped with a warning, not crash the walk."""
		get_modules.cache_clear()
		try:
			with self.assertLogs("frappe.testing.generators", level=logging.WARNING) as log_ctx:
				result = get_missing_records_doctypes("Definitely Not A Real DocType")
		finally:
			get_modules.cache_clear()
		self.assertEqual(result, [])
		self.assertTrue(
			any("Definitely Not A Real DocType" in line for line in log_ctx.output),
			f"Expected warning mentioning the missing doctype, got: {log_ctx.output}",
		)


def tearDownModule():
	"""assertions for ensuring tests didn't leave state behind"""
	assert "temp_flag_to_be_discarded" not in frappe.flags
	assert not frappe.db.exists("Currency", "STONKS")
