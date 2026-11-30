# Copyright (c) 2020, Frappe Technologies and Contributors
# License: MIT. See LICENSE

from unittest.mock import patch

import frappe
from frappe.core.doctype.installed_applications.installed_applications import (
	InvalidAppOrder,
	update_installed_apps_order,
)
from frappe.tests import IntegrationTestCase


class TestInstalledApplications(IntegrationTestCase):
	def test_order_change(self):
		update_installed_apps_order(["frappe"])
		self.assertRaises(InvalidAppOrder, update_installed_apps_order, [])
		self.assertRaises(InvalidAppOrder, update_installed_apps_order, ["frappe", "deepmind"])

	def test_user_without_region_leaves_frappe_setup_pending(self):
		self.update_versions_with_user(country=None)
		self.assertEqual(self.get_frappe_setup_flag(), 0)

	def test_user_with_region_marks_frappe_setup_complete(self):
		self.update_versions_with_user(country="Switzerland")
		self.assertEqual(self.get_frappe_setup_flag(), 1)

	def get_frappe_setup_flag(self):
		return frappe.db.get_value("Installed Application", {"app_name": "frappe"}, "is_setup_complete")

	def update_versions_with_user(self, country):
		original_country = frappe.db.get_single_value("System Settings", "country")
		original_setup_complete = frappe.db.get_single_value("System Settings", "setup_complete")
		original_flag = self.get_frappe_setup_flag()

		def restore():
			frappe.db.set_single_value("System Settings", "country", original_country)
			frappe.db.set_single_value("System Settings", "setup_complete", original_setup_complete)
			frappe.db.set_value(
				"Installed Application", {"app_name": "frappe"}, "is_setup_complete", original_flag
			)

		self.addCleanup(restore)
		frappe.db.set_single_value("System Settings", "country", country)
		frappe.db.set_value("Installed Application", {"app_name": "frappe"}, "is_setup_complete", 0)
		with patch(
			"frappe.core.doctype.installed_applications.installed_applications.has_non_admin_user",
			return_value=True,
		):
			frappe.get_single("Installed Applications").update_versions()
