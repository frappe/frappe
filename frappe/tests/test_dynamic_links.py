# Copyright (c) 2015, Frappe Technologies Pvt. Ltd. and Contributors
# License: MIT. See LICENSE
import frappe
from frappe.tests import IntegrationTestCase
from frappe.tests.utils import delete_audit_records_since, delete_committed_docs
from frappe.utils.testutils import add_custom_field

CUSTOM_FIELDS = {"test_ref_doc": ("Link", "DocType"), "test_ref_name": ("Dynamic Link", "test_ref_doc")}


class TestDynamicLinks(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.started = frappe.utils.now_datetime()
		for fieldname, (fieldtype, options) in CUSTOM_FIELDS.items():
			add_custom_field("Event", fieldname, fieldtype, options)
		frappe.db.commit()  # nosemgrep

	@classmethod
	def tearDownClass(cls):
		try:
			delete_committed_docs("Custom Field", *(f"Event-{fieldname}" for fieldname in CUSTOM_FIELDS))
			# deleting a custom field keeps its column
			for fieldname in CUSTOM_FIELDS:
				frappe.db.sql_ddl(f"ALTER TABLE `tabEvent` DROP COLUMN IF EXISTS `{fieldname}`")
			frappe.clear_cache(doctype="Event")
			delete_audit_records_since(cls.started)
			frappe.db.commit()  # nosemgrep
		finally:
			super().tearDownClass()

	def setUp(self):
		frappe.db.delete("Email Unsubscribe")

	def test_delete_normal(self):
		event = frappe.get_doc(
			{
				"doctype": "Event",
				"subject": "test-for-delete",
				"starts_on": "2014-01-01",
				"event_type": "Public",
			}
		).insert()

		unsub = frappe.get_doc(
			{
				"doctype": "Email Unsubscribe",
				"email": "test@example.com",
				"reference_doctype": event.doctype,
				"reference_name": event.name,
			}
		).insert()

		event.delete()

		self.assertFalse(frappe.db.exists("Email Unsubscribe", unsub.name))

	def test_delete_with_comment(self):
		event = frappe.get_doc(
			{
				"doctype": "Event",
				"subject": "test-for-delete-1",
				"starts_on": "2014-01-01",
				"event_type": "Public",
			}
		).insert()
		event.add_comment("Comment", "test")

		self.assertTrue(
			frappe.get_all("Comment", filters={"reference_doctype": "Event", "reference_name": event.name})
		)
		event.delete()
		self.assertFalse(
			frappe.get_all("Comment", filters={"reference_doctype": "Event", "reference_name": event.name})
		)

	def test_custom_fields(self):
		unsub = frappe.get_doc(
			{"doctype": "Email Unsubscribe", "email": "test@example.com", "global_unsubscribe": 1}
		).insert()

		event = frappe.get_doc(
			{
				"doctype": "Event",
				"subject": "test-for-delete-2",
				"starts_on": "2014-01-01",
				"event_type": "Public",
				"test_ref_doc": unsub.doctype,
				"test_ref_name": unsub.name,
			}
		).insert()

		self.assertRaises(frappe.LinkExistsError, unsub.delete)

		event.test_ref_doc = None
		event.test_ref_name = None
		event.save()

		unsub.delete()
