# Copyright (c) 2026, Frappe Technologies and Contributors
# See license.txt

import frappe
from frappe.core.doctype.user.test_user import test_user
from frappe.desk.doctype.global_search_settings.global_search_settings import (
	get_doctypes_for_global_search,
	reset_global_search_settings_doctypes,
)
from frappe.model.meta import clear_meta_cache
from frappe.tests import IntegrationTestCase

# On IntegrationTestCase, the doctype test records and all
# link-field test record dependencies are recursively loaded
# Use these module variables to add/remove to/from that list
EXTRA_TEST_RECORD_DEPENDENCIES = []  # eg. ["User"]
IGNORE_TEST_RECORD_DEPENDENCIES = []  # eg. ["User"]


class IntegrationTestGlobalSearchSettings(IntegrationTestCase):
	"""
	Integration tests for GlobalSearchSettings.
	Use this class for testing interactions between multiple components.
	"""

	def setUp(self):
		self.addCleanup(frappe.cache.hdel, "global_search", "search_priorities")

	def _set_allowed_doctypes(self, doctypes):
		settings = frappe.get_single("Global Search Settings")
		settings.allowed_in_global_search = []
		for dt in doctypes:
			settings.append("allowed_in_global_search", {"document_type": dt})
		return settings

	def test_reset_requires_write_permission(self):
		with test_user(roles=["Desk User"]) as user, self.set_user(user.name):
			self.assertRaises(frappe.PermissionError, reset_global_search_settings_doctypes)

		with test_user(roles=["System Manager"]) as user, self.set_user(user.name):
			reset_global_search_settings_doctypes()

	def test_valid_save_and_empty_list(self):
		with test_user(roles=["System Manager"]) as user, self.set_user(user.name):
			get_doctypes_for_global_search()

			settings = self._set_allowed_doctypes(["Event", "ToDo", "Note"])
			settings.save()
			self.assertEqual(get_doctypes_for_global_search(), ["Event", "ToDo", "Note"])

			settings = self._set_allowed_doctypes([])
			settings.save()
			self.assertEqual(get_doctypes_for_global_search(), [])

	def test_rejects_core_doctypes_preserving_order_and_duplicates(self):
		with test_user(roles=["System Manager"]) as user, self.set_user(user.name):
			settings = self._set_allowed_doctypes(["User", "Event", "File"])
			with self.assertRaises(frappe.ValidationError) as ctx:
				settings.save()
			self.assertIn("<strong>User</strong>, <strong>File</strong>", str(ctx.exception))

			settings = self._set_allowed_doctypes(["File", "File"])
			with self.assertRaises(frappe.ValidationError) as ctx:
				settings.save()
			self.assertIn("<strong>File</strong>, <strong>File</strong>", str(ctx.exception))

			settings = self._set_allowed_doctypes(["ToDo", "ToDo", "File"])
			with self.assertRaises(frappe.ValidationError) as ctx:
				settings.save()
			self.assertIn("Core Modules", str(ctx.exception))
			self.assertIn("<strong>File</strong>", str(ctx.exception))

			if frappe.db.db_type == "mariadb":
				settings = self._set_allowed_doctypes(["file"])
				with self.assertRaises(frappe.ValidationError):
					settings.validate()

	def test_rejects_duplicate_doctypes_preserving_order(self):
		with test_user(roles=["System Manager"]) as user, self.set_user(user.name):
			settings = self._set_allowed_doctypes(["ToDo", "Event", "Event", "ToDo"])
			with self.assertRaises(frappe.ValidationError) as ctx:
				settings.save()
			self.assertIn("<strong>Event</strong>, <strong>ToDo</strong>", str(ctx.exception))

			settings = self._set_allowed_doctypes(["ToDo", "ToDo", "ToDo"])
			with self.assertRaises(frappe.ValidationError) as ctx:
				settings.save()
			self.assertIn("<strong>ToDo</strong>, <strong>ToDo</strong>", str(ctx.exception))

	def test_rejects_blank_and_missing_doctypes(self):
		with test_user(roles=["System Manager"]) as user, self.set_user(user.name):
			for blank in (None, ""):
				settings = self._set_allowed_doctypes(["Event", blank])
				with self.assertRaises(frappe.DoesNotExistError):
					settings.save()

			settings = self._set_allowed_doctypes(["NonExistentDocTypeForGlobalSearchTest"])
			with self.assertRaises(frappe.LinkValidationError):
				settings.save()

			settings = self._set_allowed_doctypes(["NonExistentDocTypeForGlobalSearchTest"])
			with self.assertRaises(frappe.DoesNotExistError):
				settings.validate()

	def test_validate_batches_doctype_module_lookup(self):
		non_core_doctypes = [
			"Contact",
			"Address",
			"ToDo",
			"Note",
			"Event",
			"Dashboard",
			"Country",
			"Currency",
			"Letter Head",
			"Workflow",
		]
		with test_user(roles=["System Manager"]) as user, self.set_user(user.name):
			settings = self._set_allowed_doctypes(non_core_doctypes)
			frappe.get_meta("DocType")
			frappe.db.get_table_columns("DocType")
			for dt in non_core_doctypes:
				clear_meta_cache(dt)

			with self.assertQueryCount(1):
				settings.validate()

			for dt in non_core_doctypes:
				self.assertIsNone(frappe.client_cache.get_value(f"doctype_meta::{dt}"))
