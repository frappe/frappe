# Copyright (c) 2024, Frappe Technologies and Contributors
# See license.txt

import frappe
from frappe.core.doctype.permission_inspector.permission_inspector import inspect
from frappe.tests import IntegrationTestCase


class TestPermissionInspector(IntegrationTestCase):
	def test_inspect_explains_access(self):
		inspected = frappe.get_doc(
			{"doctype": "User", "email": "inspected@example.com", "first_name": "Inspected"}
		).insert()
		inspector = frappe.get_doc(
			{"doctype": "User", "email": "inspector@example.com", "first_name": "Inspector"}
		).insert()
		inspector.add_roles("System Manager")

		with self.set_user(inspector.name):
			result = inspect("ToDo", inspected.name, "read")

		self.assertTrue(result["allowed"])
		self.assertEqual(result["user"], "inspected@example.com")
		self.assertIn("All", result["roles"])
		self.assertTrue(result["access"]["read"])
		self.assertFalse(result["access"]["export"])
		self.assertIn(result["roles"], [step["data"] for step in result["steps"]])
		self.assertIn("Output of has_permission: True", result["output"])

	def test_inspect_needs_access_to_inspector(self):
		user = frappe.get_doc(
			{"doctype": "User", "email": "no-inspector@example.com", "first_name": "No Inspector"}
		).insert()

		with self.set_user(user.name), self.assertRaises(frappe.PermissionError):
			inspect("ToDo", user.name, "read")
