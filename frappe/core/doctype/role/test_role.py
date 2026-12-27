# Copyright (c) 2015, Frappe Technologies Pvt. Ltd. and Contributors
# License: MIT. See LICENSE

import frappe
from frappe.core.doctype.role.role import get_info_based_on_role
from frappe.permissions import reset_perms
from frappe.tests import IntegrationTestCase
from frappe.utils import get_user_by_email


class TestUser(IntegrationTestCase):
	def test_disable_role(self):
		user = get_user_by_email("test@example.com")
		frappe.get_doc("User", user).add_roles("_Test Role 3")

		role = frappe.get_doc("Role", "_Test Role 3")
		role.disabled = 1
		role.save()

		self.assertTrue("_Test Role 3" not in frappe.get_roles(user))

		role = frappe.get_doc("Role", "_Test Role 3")
		role.disabled = 0
		role.save()

		frappe.get_doc("User", user).add_roles("_Test Role 3")
		self.assertTrue("_Test Role 3" in frappe.get_roles(user))

	def test_change_desk_access(self):
		"""if we change desk acecss from role, remove from user"""
		if user := get_user_by_email("test-user-for-desk-access@example.com"):
			frappe.delete_doc("User", user)
		frappe.delete_doc_if_exists("Role", "desk-access-test")
		user = frappe.get_doc(
			doctype="User", email="test-user-for-desk-access@example.com", first_name="test"
		).insert()
		role = frappe.get_doc(doctype="Role", role_name="desk-access-test", desk_access=0).insert()
		user.add_roles(role.name)
		user.save()
		self.assertTrue(user.user_type == "Website User")
		role.desk_access = 1
		role.save()
		user.reload()
		self.assertTrue(user.user_type == "System User")
		role.desk_access = 0
		role.save()
		user.reload()
		self.assertTrue(user.user_type == "Website User")

	def test_a_row_of_a_deleted_user_does_not_stop_a_role(self):
		"""Fixture sync skips the rest of role.json when one role can't be saved."""
		role = frappe.get_doc(doctype="Role", role_name=frappe.generate_hash(), desk_access=0).insert()
		user = frappe.get_doc(
			doctype="User", email=f"{frappe.generate_hash()}@example.com", first_name="test"
		).insert()
		user.add_roles(role.name)
		frappe.get_doc(
			doctype="Has Role",
			parent="deleted-user",
			parenttype="User",
			parentfield="roles",
			role=role.name,
		).db_insert()

		role.desk_access = 1
		role.save()

		self.assertEqual(frappe.db.get_value("User", user.name, "user_type"), "System User")

	def test_get_users_by_role(self):
		role = "System Manager"
		sys_managers = get_info_based_on_role(role, field="name")

		for user in sys_managers:
			self.assertIn(role, frappe.get_roles(user))

		self.assertIn("Administrator", sys_managers)
		self.assertNotIn("Guest", get_info_based_on_role("Guest", field="name"))

	def test_has_role_query_needs_parent_doctype(self):
		user = get_user_by_email("test@example.com")
		frappe.get_doc("User", user).add_roles("_Test Role 2")
		frappe.set_user("test@example.com")
		try:
			self.assertRaises(
				frappe.PermissionError,
				frappe.get_list,
				"Has Role",
				filters={"role": "_Test Role 2", "parenttype": "User"},
				fields=["parent"],
			)

			parents = frappe.get_list(
				"Has Role",
				filters={"role": "_Test Role 2", "parenttype": "User"},
				fields=["parent"],
				parent_doctype="User",
			)
			self.assertIn(user, [p.parent for p in parents])
		finally:
			frappe.set_user("Administrator")

	def test_replicate_role_keeps_access_of_other_roles(self):
		reset_perms("Help Article")
		self.addCleanup(frappe.clear_cache)

		contributor = frappe.get_doc(
			{
				"doctype": "User",
				"email": "kb-contributor@example.com",
				"first_name": "KB Contributor",
				"send_welcome_email": 0,
				"roles": [{"role": "Knowledge Base Contributor"}],
			}
		).insert()

		editor_role = frappe.get_doc("Role", "Knowledge Base Editor")
		copied_role = editor_role.replicate_role("Knowledge Base Editor", "_Test Knowledge Base Editor Copy")

		self.assertTrue(frappe.db.exists("Custom DocPerm", {"parent": "Help Article", "role": copied_role}))
		with self.set_user(contributor.name):
			self.assertTrue(frappe.has_permission("Help Article", "read"))
