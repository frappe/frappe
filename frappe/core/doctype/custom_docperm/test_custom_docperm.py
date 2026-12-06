# Copyright (c) 2015, Frappe Technologies and Contributors
# License: MIT. See LICENSE
import frappe
from frappe.permissions import reset_perms, sync_custom_perms_with_standard
from frappe.tests import IntegrationTestCase


class TestCustomDocPerm(IntegrationTestCase):
	def test_if_owner_cleared_for_high_permlevel(self):
		"""`if_owner` is only honoured at permlevel 0; it is cleared at higher levels."""
		perm = frappe.new_doc("Custom DocPerm")
		perm.update({"parent": "User", "role": "All", "permlevel": 1, "if_owner": 1, "read": 1})
		perm.validate()
		self.assertEqual(perm.if_owner, 0)

		perm = frappe.new_doc("Custom DocPerm")
		perm.update({"parent": "User", "role": "All", "permlevel": 0, "if_owner": 1, "read": 1})
		perm.validate()
		self.assertEqual(perm.if_owner, 1)

	def test_synced_rule_changes_reach_custom_permissions(self):
		reset_perms("Help Article")
		self.addCleanup(frappe.clear_cache, doctype="Help Article")
		_add_custom_rule("Knowledge Base Editor", read=1, write=1, delete=0, share=0)
		_add_custom_rule("System Manager", read=1)

		sync_custom_perms_with_standard(
			"Help Article",
			[
				_standard_rule("Knowledge Base Editor", sync=0, read=1, write=1, delete=1),
				_standard_rule("Knowledge Base Contributor", sync=0, read=1, write=1),
			],
			[
				_standard_rule("Knowledge Base Editor", read=1, write=1, delete=1, share=1),
				_standard_rule("Knowledge Base Contributor", read=1, write=1, print=1),
				_standard_rule("Website Manager", read=1),
				_standard_rule("System Manager", read=1, write=1, delete=1),
				_standard_rule("Workspace Manager", sync=0, read=1),
			],
			[],
		)

		editor_rule = frappe.db.get_value(
			"Custom DocPerm", _rule_filters("Knowledge Base Editor"), ["share", "delete"], as_dict=True
		)
		self.assertEqual(editor_rule, {"share": 1, "delete": 0})
		self.assertFalse(frappe.db.exists("Custom DocPerm", _rule_filters("Knowledge Base Contributor")))
		self.assertTrue(frappe.db.exists("Custom DocPerm", _rule_filters("Website Manager")))
		system_manager_rule = frappe.db.get_value(
			"Custom DocPerm", _rule_filters("System Manager"), ["write", "delete"], as_dict=True
		)
		self.assertEqual(system_manager_rule, {"write": 0, "delete": 0})
		self.assertFalse(frappe.db.exists("Custom DocPerm", _rule_filters("Workspace Manager")))

	def test_removed_synced_rule_leaves_custom_permissions_once(self):
		reset_perms("Help Article")
		self.addCleanup(frappe.clear_cache, doctype="Help Article")
		_add_custom_rule("Knowledge Base Editor", read=1)
		_add_custom_rule("Knowledge Base Contributor", read=1)
		contributor_rule = _standard_rule("Knowledge Base Contributor", read=1)
		removed_contributor_rule = _standard_rule("Knowledge Base Contributor", read=1, deleted=1)

		sync_custom_perms_with_standard("Help Article", [contributor_rule], [], [removed_contributor_rule])
		self.assertFalse(frappe.db.exists("Custom DocPerm", _rule_filters("Knowledge Base Contributor")))

		_add_custom_rule("Knowledge Base Contributor", read=1)
		sync_custom_perms_with_standard("Help Article", [], [], [removed_contributor_rule])
		self.assertTrue(frappe.db.exists("Custom DocPerm", _rule_filters("Knowledge Base Contributor")))

	def test_removing_last_visible_custom_rule_keeps_doctype_customized(self):
		reset_perms("Help Article")
		self.addCleanup(frappe.clear_cache, doctype="Help Article")
		_add_custom_rule("Knowledge Base Editor", read=1, write=1)
		_add_custom_rule("Website Manager", read=1, is_app_disabled=1)
		editor_rule = _standard_rule("Knowledge Base Editor", read=1, write=1)
		removed_editor_rule = _standard_rule("Knowledge Base Editor", read=1, write=1, deleted=1)

		sync_custom_perms_with_standard("Help Article", [editor_rule], [], [removed_editor_rule])

		editor_rule_after = frappe.db.get_value(
			"Custom DocPerm", _rule_filters("Knowledge Base Editor"), ["read", "write"], as_dict=True
		)
		self.assertEqual(editor_rule_after, {"read": 0, "write": 0})


def _standard_rule(role, sync=1, **permissions):
	return frappe._dict(role=role, permlevel=0, if_owner=0, sync_to_custom_permissions=sync, **permissions)


def _add_custom_rule(role, **permissions):
	frappe.get_doc(
		{
			"doctype": "Custom DocPerm",
			"parent": "Help Article",
			"parenttype": "DocType",
			"parentfield": "permissions",
			"role": role,
			**permissions,
		}
	).insert(ignore_permissions=True)


def _rule_filters(role):
	return {"parent": "Help Article", "role": role}
