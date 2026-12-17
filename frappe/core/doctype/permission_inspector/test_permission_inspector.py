# Copyright (c) 2024, Frappe Technologies and Contributors
# See license.txt

import frappe
from frappe.core.doctype.permission_inspector.permission_inspector import get_permission_trace
from frappe.permissions import add_user_permission
from frappe.tests import IntegrationTestCase


class TestPermissionInspector(IntegrationTestCase):
	def test_role_grants(self):
		user = make_user("pi-sales@example.com", "Sales User")
		contact = make_contact("Asha")

		result = get_permission_trace("Contact", user, "write", contact)
		roles = stage(result, "roles")

		self.assertTrue(result["allowed"])
		self.assertEqual(decided(result), "roles")
		self.assertEqual(roles["data"]["granted_by"], ["Sales User"])
		self.assertEqual(len(roles["data"]["roles"]), len(set(roles["data"]["roles"])))
		self.assertEqual(stage(result, "owner")["reason"], "Not needed")
		self.assertTrue(result["log"].endswith("-> True"))

	def test_access_lists_applicable_rights(self):
		user = make_user("pi-sales@example.com", "Sales User")

		access = get_permission_trace("Contact", user, "read")["access"]

		self.assertTrue(access["read"])
		self.assertFalse(access["delete"])
		self.assertIn("import", access)
		self.assertNotIn("cancel", access)

	def test_creator_rule_grants(self):
		user = make_user("pi-creator@example.com")
		contact = make_contact("Bina", owner=user)

		result = get_permission_trace("Contact", user, "write", contact)

		self.assertTrue(result["allowed"])
		self.assertEqual(decided(result), "owner")
		self.assertEqual(stage(result, "roles")["status"], "miss")
		self.assertEqual(stage(result, "owner")["status"], "grant")

	def test_hook_denies_and_sharing_is_still_checked(self):
		user = make_user("pi-todo@example.com")
		todo = frappe.get_doc({"doctype": "ToDo", "description": "Renew the lease"}).insert()
		frappe.share.add("ToDo", todo.name, user, read=1)

		result = get_permission_trace("ToDo", user, "write", todo.name)
		sharing = stage(result, "sharing")

		self.assertFalse(result["allowed"])
		self.assertEqual(decided(result), "hooks")
		self.assertEqual(stage(result, "hooks")["status"], "deny")
		self.assertEqual(stage(result, "roles")["reason"], "Not reached")
		self.assertEqual(sharing["status"], "miss")
		self.assertEqual(sharing["data"]["shared_for"], ["read"])

	def test_user_permission_denies(self):
		user = make_user("pi-restricted@example.com", "Sales User")
		allowed, other = make_contact("Chitra"), make_contact("Dev")
		add_user_permission("Contact", allowed, user)

		result = get_permission_trace("Contact", user, "read", other)

		self.assertFalse(result["allowed"])
		self.assertEqual(decided(result), "user_permissions")
		self.assertEqual(stage(result, "roles")["status"], "grant")
		self.assertEqual(stage(result, "user_permissions")["reason"], "Not one of the 1 allowed")
		self.assertEqual(stage(result, "sharing")["reason"], "Not shared")

	def test_sharing_grants(self):
		user = make_user("pi-shared@example.com")
		contact = make_contact("Esha")
		frappe.share.add("Contact", contact, user, read=1)

		result = get_permission_trace("Contact", user, "read", contact)

		self.assertTrue(result["allowed"])
		self.assertEqual(decided(result), "sharing")
		self.assertEqual(stage(result, "owner")["status"], "miss")

	def test_select_falls_back_to_read(self):
		user = make_user("pi-select@example.com", "Sales User")
		contact = make_contact("Farah")

		result = get_permission_trace("Contact", user, "select", contact)

		self.assertTrue(result["allowed"])
		self.assertEqual(decided(result), "read")
		self.assertEqual(stage(result, "read")["status"], "grant")

	def test_right_that_does_not_apply(self):
		user = make_user("pi-cancel@example.com", "Sales User")
		contact = make_contact("Gauri")

		result = get_permission_trace("Contact", user, "cancel", contact)

		self.assertFalse(result["allowed"])
		self.assertEqual(decided(result), "roles")
		self.assertEqual(stage(result, "roles")["reason"], "Contact isn't submittable")
		self.assertEqual(stage(result, "owner")["reason"], "Doesn't apply")

	def test_administrator(self):
		result = get_permission_trace("Contact", "Administrator", "delete")

		self.assertTrue(result["allowed"])
		self.assertEqual(result["stages"][0]["stage"], "administrator")
		self.assertEqual(decided(result), "administrator")

	def test_missing_document(self):
		user = make_user("pi-missing@example.com", "Sales User")

		result = get_permission_trace("Contact", user, "read", "No Such Contact")

		self.assertIn("not_found", result)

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
