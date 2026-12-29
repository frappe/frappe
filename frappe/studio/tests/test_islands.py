import json
import os
import shutil
from unittest.mock import patch

import frappe
from frappe.studio.doctype.studio_app.test_studio_app import make_studio_app, make_studio_page, write_file
from frappe.studio.islands import get_island_assets
from frappe.tests import IntegrationTestCase
from frappe.utils.island import get_island_assets as resolve_island


class TestIslands(IntegrationTestCase):
	def setUp(self):
		self.app = make_studio_app(app_name="island-" + frappe.generate_hash(length=8), publish_as_island=1)
		self.page = make_studio_page(self.app.name)
		self.island = f"frappe.studio.{self.app.name}"
		self.addCleanup(shutil.rmtree, self.app.get_build_path(), True)
		self.write_manifest(
			{
				f"../../../.temp-app-renderers/island-{self.app.name}.js": {
					"file": "assets/studioIsland-1.js"
				},
				"style.css": {"file": "assets/style-1.css"},
			}
		)

	def test_an_app_published_as_an_island_resolves_to_its_build(self):
		assets = f"/files/app_builds/{self.app.name}/assets"
		self.assertEqual(
			resolve_island(self.island),
			{"js": f"{assets}/studioIsland-1.js", "css": f"{assets}/style-1.host.css"},
		)

	def test_a_registered_island_takes_precedence_over_studio(self):
		script = "/assets/frappe/dist/island/registered.js"
		with patch("frappe.utils.island.get_assets_json", return_value={f"{self.island}.island.js": script}):
			self.assertEqual(resolve_island(self.island), {"js": script, "css": None})

	def test_an_app_with_the_setting_off_is_not_an_island(self):
		self.app.db_set("publish_as_island", 0)
		self.assertIsNone(get_island_assets(self.island))

	def test_an_app_without_published_pages_is_not_an_island(self):
		self.page.db_set("published", 0)
		self.assertIsNone(get_island_assets(self.island))

	def test_an_app_built_before_the_setting_was_on_is_not_an_island_and_logs_no_error(self):
		self.write_manifest(
			{f"../../../.temp-app-renderers/renderer-{self.app.name}.js": {"file": "assets/renderer.js"}}
		)
		with patch("frappe.log_error") as log_error:
			self.assertIsNone(get_island_assets(self.island))
		log_error.assert_not_called()

	def test_only_a_studio_island_name_resolves(self):
		self.assertIsNone(get_island_assets(self.app.name))
		self.assertIsNone(get_island_assets("frappe.studio.no-such-studio-app"))

	def write_manifest(self, manifest):
		path = os.path.join(self.app.get_build_path(), ".vite", "manifest.json")
		write_file(path, json.dumps(manifest))
