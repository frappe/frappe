import os
import tempfile
from unittest.mock import patch

import frappe
from frappe.sessions import get_current_build_version
from frappe.tests import IntegrationTestCase
from frappe.tests.test_api import FrappeAPITestCase, get_test_user
from frappe.utils import get_build_version


class TestCurrentBuildVersion(IntegrationTestCase):
	def setUp(self):
		sites_path = tempfile.TemporaryDirectory()
		self.addCleanup(sites_path.cleanup)
		self.assets_json = os.path.join(sites_path.name, "assets", "assets.json")
		self.enterContext(patch.object(frappe.local, "sites_path", sites_path.name))

	def build_assets(self, built_at: int):
		os.makedirs(os.path.dirname(self.assets_json), exist_ok=True)
		with open(self.assets_json, "w") as f:
			f.write("{}")
		os.utime(self.assets_json, (built_at, built_at))

	def test_is_the_version_the_page_boots_with(self):
		self.build_assets(1_700_000_000)
		self.assertEqual(get_current_build_version(), get_build_version())

	def test_changes_with_each_build(self):
		self.build_assets(1_700_000_000)
		before = get_current_build_version()
		self.build_assets(1_700_000_100)
		self.assertNotEqual(get_current_build_version(), before)

	def test_is_unknown_without_built_assets(self):
		self.assertIsNone(get_current_build_version())
		self.assertTrue(get_build_version())


class TestCurrentBuildVersionAPI(FrappeAPITestCase):
	def test_is_a_read_for_signed_in_users(self):
		path = self.method("frappe.sessions.get_current_build_version")

		self.assertEqual(self.get(path, {"sid": self.sid}).status_code, 200)
		self.assertEqual(self.post(path, {"sid": self.sid}).status_code, 403)
		self.assertEqual(self.get(path, {"sid": "Guest"}).status_code, 403)

	def test_website_user_can_read_it(self):
		with self.set_user(get_test_user("Website User")):
			frappe.is_whitelisted(get_current_build_version)
