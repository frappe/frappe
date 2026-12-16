# Copyright (c) 2025, Frappe Technologies and Contributors
# See license.txt

import frappe
from frappe.core.doctype.permission_type.permission_type import CUSTOM_FIELD_TARGET
from frappe.permissions import update_permission_property
from frappe.tests import IntegrationTestCase
from frappe.tests.utils import (
	delete_audit_records,
	delete_docs_if_committed,
	drop_columns,
	recording_audit_records,
)

# On IntegrationTestCase, the doctype test records and all
# link-field test record dependencies are recursively loaded
# Use these module variables to add/remove to/from that list
EXTRA_TEST_RECORD_DEPENDENCIES = []  # eg. ["User"]
IGNORE_TEST_RECORD_DEPENDENCIES = []  # eg. ["User"]


class IntegrationTestPermissionType(IntegrationTestCase):
	"""
	Integration tests for PermissionType.
	Use this class for testing interactions between multiple components.
	"""

	def setUp(self):
		# the DDL commits the permission logs creating a permission type writes; runs after the cleanups
		self.addCleanup(delete_committed_audit_records, self.enterContext(recording_audit_records()))

	def test_approve_ptype_on_blog_post(self):
		"""Test that custom permission types are applied correctly."""
		user_role = "Website Manager"
		doc_type = "Web Page"
		ptype_name = "approve"

		user = self._create_test_user("test_approve_permission@example.com", user_role)

		ptype_doc = self._create_permission_type(ptype_name, doc_type)

		self._verify_custom_fields_created(ptype_doc, doc_type)

		self._verify_user_lacks_permission(doc_type, ptype_name, user.name)

		update_permission_property(doctype=doc_type, role=user_role, permlevel=0, ptype=ptype_name, value=1)

		self._verify_user_has_permission(doc_type, ptype_name, user.name)

		update_permission_property(doctype=doc_type, role=user_role, permlevel=0, ptype=ptype_name, value=0)

	def test_same_perm_type_multiple_doctypes(self):
		"""Regression: same perm_type for two different doc_types must update depends_on on the shared Custom Field."""
		ptype_name = "multi_dt_ptype"
		doc_type_a = "Web Page"
		doc_type_b = "ToDo"

		self._create_permission_type(ptype_name, doc_type_a)
		ptype_b = self._create_permission_type(ptype_name, doc_type_b)

		for target in ["Custom DocPerm", "DocPerm", "DocShare"]:
			custom_field = frappe.get_doc("Custom Field", {"dt": target, "fieldname": ptype_name})
			self.assertIn(doc_type_a, custom_field.depends_on)
			self.assertIn(doc_type_b, custom_field.depends_on)

		# deleting one sibling should update depends_on, not delete the field
		frappe.delete_doc("Permission Type", ptype_b.name, force=True)
		for target in ["Custom DocPerm", "DocPerm", "DocShare"]:
			custom_field = frappe.get_doc("Custom Field", {"dt": target, "fieldname": ptype_name})
			self.assertNotIn(doc_type_b, custom_field.depends_on)
			self.assertIn(doc_type_a, custom_field.depends_on)

	def test_doctype_ptype_map_cache_invalidated(self):
		"""get_doctype_ptype_map() is the source boot exposes to the client (frappe.perm) so it
		can mirror server-side get_rights(); its (site-cached) value must reflect ptype creation
		and deletion immediately. See https://github.com/frappe/frappe/issues/40233
		"""
		from frappe.core.doctype.permission_type.permission_type import get_doctype_ptype_map

		ptype_name = "map_cache_ptype"
		doc_type = "ToDo"

		# prime the site cache so a stale entry would be returned if it isn't invalidated
		get_doctype_ptype_map()

		ptype_doc = self._create_permission_type(ptype_name, doc_type)
		self.assertIn(ptype_name, get_doctype_ptype_map().get(doc_type, []))

		frappe.delete_doc("Permission Type", ptype_doc.name, force=True)
		self.assertNotIn(ptype_name, get_doctype_ptype_map().get(doc_type, []))

	def test_permission_type_creation_reserved_name(self):
		"""Test that permission types with reserved names are rejected."""
		doc = frappe.get_doc(
			{
				"doctype": "Permission Type",
				"perm_type": "read",
				"doc_type": "ToDo",
				"module": "Core",
			}
		)

		with self.assertRaises(frappe.exceptions.ValidationError):
			doc.insert()

	def _create_test_user(self, email, role):
		"""Create a test user with the specified role."""
		user = frappe.new_doc("User")
		user.email = email
		user.first_name = email.split("@", 1)[0]
		user.send_welcome_email = 0
		user.insert(ignore_if_duplicate=True)
		# creating a permission type later commits the user on MariaDB
		self.addCleanup(delete_docs_if_committed, "User", user.name)
		user.reload()
		user.add_roles(role)
		return user

	def _create_permission_type(self, name, doc_type):
		"""Create a permission type for the specified doctype."""
		ptype_doc = frappe.get_doc(
			{
				"doctype": "Permission Type",
				"perm_type": name,
				"doc_type": doc_type,
				"module": "Core",
			}
		)
		ptype_doc.insert(ignore_if_duplicate=True)
		self.addCleanup(drop_permission_type, ptype_doc.name, ptype_doc.perm_type)
		ptype_doc.reload()
		return ptype_doc

	def _verify_custom_fields_created(self, ptype_doc, doc_type):
		"""Verify that custom fields are created for the permission type."""
		for target in ["Custom DocPerm", "DocPerm", "DocShare"]:
			custom_field = frappe.get_doc("Custom Field", {"dt": target, "fieldname": ptype_doc.perm_type})
			self.assertEqual(custom_field.dt, target)
			self.assertEqual(custom_field.fieldname, ptype_doc.perm_type)
			self.assertEqual(custom_field.fieldtype, "Check")
			self.assertIn(doc_type, custom_field.depends_on)

	def _verify_user_lacks_permission(self, doc_type, ptype_name, user_name):
		"""Verify that user does not have the specified permission type."""
		self.assertFalse(frappe.has_permission(doc_type, ptype=ptype_name, user=user_name))

	def _verify_user_has_permission(self, doc_type, ptype_name, user_name):
		"""Verify that user has the specified permission type."""
		self.assertTrue(frappe.has_permission(doc_type, ptype=ptype_name, user=user_name))


def drop_permission_type(name, perm_type):
	"""Remove a permission type a test created, with its custom fields and their columns.

	Its custom fields add columns, which commits on MariaDB, so the rollback after a test does not
	remove it. Deleting a custom field keeps its column. Commits.
	"""
	delete_docs_if_committed("Permission Type", name)
	if not frappe.db.exists("Permission Type", {"perm_type": perm_type}):
		delete_docs_if_committed("Custom Field", *(f"{target}-{perm_type}" for target in CUSTOM_FIELD_TARGET))
		for target in CUSTOM_FIELD_TARGET:
			drop_columns(target, perm_type)


def delete_committed_audit_records(audit_records):
	frappe.db.rollback()
	delete_audit_records(audit_records)
	frappe.db.commit()  # nosemgrep
