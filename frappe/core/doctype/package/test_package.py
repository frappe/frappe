# Copyright (c) 2021, Frappe Technologies and Contributors
# See license.txt

import json
import os
import shutil
from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase


class TestPackage(FrappeTestCase):
	def test_package_release(self):
		make_test_package()
		make_test_module()
		make_test_doctype()
		make_test_server_script()
		make_test_web_page()

		# make release
		frappe.get_doc(dict(doctype="Package Release", package="Test Package", publish=1)).insert()

		self.assertTrue(os.path.exists(frappe.get_site_path("packages", "test-package")))
		self.assertTrue(
			os.path.exists(frappe.get_site_path("packages", "test-package", "test_module_for_package"))
		)
		self.assertTrue(
			os.path.exists(
				frappe.get_site_path(
					"packages",
					"test-package",
					"test_module_for_package",
					"doctype",
					"test_doctype_for_package",
				)
			)
		)
		with open(
			frappe.get_site_path(
				"packages",
				"test-package",
				"test_module_for_package",
				"doctype",
				"test_doctype_for_package",
				"test_doctype_for_package.json",
			)
		) as f:
			doctype = json.loads(f.read())
			self.assertEqual(doctype["doctype"], "DocType")
			self.assertEqual(doctype["name"], "Test DocType for Package")
			self.assertEqual(doctype["fields"][0]["fieldname"], "test_field")

	def test_release_exports_only_custom_modules(self):
		package = self.make_package("test-app-module-package")
		frappe.db.set_value("Module Def", "Geo", "package", package.name)

		with patch("frappe.core.doctype.package_release.package_release.export_doc") as export_doc:
			self.make_release(package)
		export_doc.assert_not_called()

	def make_package(self, package_name):
		self.addCleanup(shutil.rmtree, frappe.get_site_path("packages", package_name), True)
		return frappe.get_doc(
			doctype="Package", name=package_name, package_name=package_name, readme="# Test"
		).insert()

	def make_release(self, package):
		release = frappe.get_doc(doctype="Package Release", package=package.name, publish=1).insert()
		self.addCleanup(os.remove, frappe.get_site_path("public", release.path.lstrip("/")))
		return release


def make_test_package():
	if not frappe.db.exists("Package", "Test Package"):
		frappe.get_doc(
			dict(doctype="Package", name="Test Package", package_name="test-package", readme="# Test Package")
		).insert()


def make_test_module():
	if not frappe.db.exists("Module Def", "Test Module for Package"):
		frappe.get_doc(
			dict(
				doctype="Module Def",
				module_name="Test Module for Package",
				custom=1,
				app_name="frappe",
				package="Test Package",
			)
		).insert()


def make_test_doctype():
	if not frappe.db.exists("DocType", "Test DocType for Package"):
		frappe.get_doc(
			dict(
				doctype="DocType",
				name="Test DocType for Package",
				custom=1,
				module="Test Module for Package",
				autoname="Prompt",
				fields=[dict(fieldname="test_field", fieldtype="Data", label="Test Field")],
			)
		).insert()


def make_test_server_script():
	if not frappe.db.exists("Server Script", "Test Script for Package"):
		frappe.get_doc(
			dict(
				doctype="Server Script",
				name="Test Script for Package",
				module="Test Module for Package",
				script_type="DocType Event",
				reference_doctype="Test DocType for Package",
				doctype_event="Before Save",
				script='frappe.msgprint("Test")',
			)
		).insert()


def make_test_web_page():
	if not frappe.db.exists("Web Page", "test-web-page-for-package"):
		frappe.get_doc(
			dict(
				doctype="Web Page",
				module="Test Module for Package",
				main_section="Some content",
				published=1,
				title="Test Web Page for Package",
			)
		).insert()
