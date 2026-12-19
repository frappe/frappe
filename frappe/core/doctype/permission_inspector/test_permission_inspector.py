# Copyright (c) 2024, Frappe Technologies and Contributors
# See license.txt

import frappe
from frappe.core.doctype.permission_inspector.permission_inspector import get_permission_trace
from frappe.permissions import add_user_permission
from frappe.tests import IntegrationTestCase


class TestPermissionInspector(IntegrationTestCase):
	def test_role_grants(self):
		user = make_user("pi-sales@example.com", "Sales User")

		result = get_permission_trace("Contact", user, "write", make_contact("Asha"))

		self.assertTrue(result["allowed"])
		self.assertEqual(decided(result), "roles")
		self.assertEqual(stage(result, "roles")["data"]["granted_by"], ["Sales User"])

	def test_creator_rule_grants(self):
		user = make_user("pi-creator@example.com")

		result = get_permission_trace("Contact", user, "write", make_contact("Bina", owner=user))

		self.assertTrue(result["allowed"])
		self.assertEqual(decided(result), "owner")

	def test_sharing_is_checked_after_a_hook_denies(self):
		user = make_user("pi-todo@example.com")
		todo = frappe.get_doc({"doctype": "ToDo", "description": "Renew the lease"}).insert()
		frappe.share.add("ToDo", todo.name, user, read=1)

		result = get_permission_trace("ToDo", user, "write", todo.name)

		self.assertFalse(result["allowed"])
		self.assertEqual(decided(result), "hooks")
		self.assertEqual(stage(result, "sharing")["data"]["shared_for"], ["read"])

	def test_user_permission_denies(self):
		user = make_user("pi-restricted@example.com", "Sales User")
		add_user_permission("Contact", make_contact("Chitra"), user)

		result = get_permission_trace("Contact", user, "read", make_contact("Dev"))

		self.assertFalse(result["allowed"])
		self.assertEqual(decided(result), "user_permissions")

	def test_select_falls_back_to_read(self):
		user = make_user("pi-select@example.com", "Sales User")

		result = get_permission_trace("Contact", user, "select", make_contact("Farah"))

		self.assertTrue(result["allowed"])
		self.assertEqual(decided(result), "read")

	def test_right_that_does_not_apply(self):
		user = make_user("pi-cancel@example.com", "Sales User")

		result = get_permission_trace("Contact", user, "cancel", make_contact("Gauri"))

		self.assertFalse(result["allowed"])
		self.assertEqual(stage(result, "roles")["reason"], "Contact isn't submittable")
		self.assertNotIn("cancel", result["access"])

	def test_needs_access_to_inspector(self):
		user = make_user("no-inspector@example.com")

		with self.set_user(user), self.assertRaises(frappe.PermissionError):
			get_permission_trace("ToDo", user, "read")


def stage(result, name):
	return next(s for s in result["stages"] if s["stage"] == name)


def decided(result):
	return next(s["stage"] for s in result["stages"] if s["decided"])


def make_user(email, *roles):
	user = frappe.get_doc({"doctype": "User", "email": email, "first_name": email.split("@")[0]}).insert()
	if roles:
		user.add_roles(*roles)
	return user.name


def make_contact(first_name, owner=None):
	name = frappe.get_doc({"doctype": "Contact", "first_name": first_name}).insert().name
	if owner:
		# insert() always makes the session user the owner
		frappe.db.set_value("Contact", name, "owner", owner, update_modified=False)
	return name
