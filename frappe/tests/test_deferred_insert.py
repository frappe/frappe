from unittest.mock import patch

import frappe
from frappe.deferred_insert import deferred_insert, queue_prefix, save_to_db
from frappe.tests import IntegrationTestCase
from frappe.utils import get_datetime


class TestDeferredInsert(IntegrationTestCase):
	def tearDown(self):
		frappe.cache.delete_value(f"{queue_prefix}Route History")
		super().tearDown()

	def test_deferred_insert(self):
		route_history = {"route": frappe.generate_hash(), "user": "Administrator"}
		deferred_insert("Route History", [route_history])

		save_to_db()
		self.assertTrue(frappe.db.exists("Route History", route_history))

		route_history = {"route": frappe.generate_hash(), "user": "Administrator"}
		deferred_insert("Route History", [route_history])
		frappe.clear_cache()  # deferred_insert cache keys are supposed to be persistent
		save_to_db()
		self.assertTrue(frappe.db.exists("Route History", route_history))

	def test_transient_database_failure_requeues_uncommitted_records(self):
		records = [
			{"route": f"retry-{index}-{frappe.generate_hash()}", "user": "Administrator"}
			for index in range(2)
		]
		deferred_insert("Route History", records)

		with (
			patch("frappe.deferred_insert.insert_record", side_effect=[True, frappe.QueryDeadlockError()]),
			self.assertRaises(frappe.QueryDeadlockError),
		):
			save_to_db()

		self.assertEqual(frappe.cache.llen(f"{queue_prefix}Route History"), 1)
		save_to_db()
		for record in records:
			self.assertTrue(frappe.db.exists("Route History", record))

	def test_flush_keeps_queued_creation_and_owner(self):
		frappe.set_user("Guest")
		queued = frappe.get_doc(
			{
				"doctype": "View Log",
				"viewed_by": "queued",
				"reference_doctype": "User",
				"reference_name": "Guest",
			}
		)
		queued.deferred_insert()
		explicit = frappe.new_doc("View Log")
		explicit.update(
			{
				"viewed_by": "explicit",
				"reference_doctype": "User",
				"reference_name": "Guest",
				"creation": "2020-01-01 10:00:00",
			}
		)
		explicit.deferred_insert()
		frappe.set_user("Administrator")

		save_to_db()

		row = frappe.db.get_value("View Log", {"viewed_by": "queued"}, ["creation", "owner"], as_dict=True)
		self.assertEqual(row.creation, get_datetime(queued.creation))
		self.assertEqual(row.owner, "Guest")
		row = frappe.db.get_value("View Log", {"viewed_by": "explicit"}, ["creation", "owner"], as_dict=True)
		self.assertEqual(row.creation, get_datetime("2020-01-01 10:00:00"))
		self.assertEqual(row.owner, "Guest")
