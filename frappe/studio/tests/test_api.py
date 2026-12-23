import os
from unittest.mock import patch

import frappe
from frappe.studio.api import (
	create_studio_file,
	delete_studio_file,
	get_app_files,
	get_custom_vue_components,
	get_island_app,
	get_studio_component_scripts,
	get_studio_page_scripts,
	list_studio_files,
	read_studio_file,
	rename_studio_file,
	write_studio_file,
)
from frappe.studio.doctype.studio_app.test_studio_app import (
	boot_contribution,
	make_studio_app,
	make_studio_page,
	patch_boot_hook,
)
from frappe.studio.doctype.studio_component.test_studio_component import export_scripted_component
from frappe.studio.doctype.studio_page.test_studio_page import exports_in_tempdir
from frappe.studio.utils import get_export_folder
from frappe.tests import IntegrationTestCase


class TestApi(IntegrationTestCase):
	def test_custom_components_come_only_from_studio_apps(self):
		with exports_in_tempdir():
			app = make_studio_app(
				app_name="scan-" + frappe.generate_hash(length=8), is_standard=1, frappe_app="frappe"
			)
			editor_src = frappe.get_app_source_path("frappe", "studio", "frontend", "src")
			os.makedirs(editor_src)
			with open(os.path.join(editor_src, "Toolbar.vue"), "w") as f:
				f.write("<template><div /></template>")

			self.assertEqual(get_custom_vue_components("frappe", app.name), [])

	def test_custom_components_stay_within_their_own_app(self):
		"""The build resolves them per app folder, so a sibling app's component must not show up."""
		with exports_in_tempdir():
			owner = make_studio_app(
				app_name="owner-" + frappe.generate_hash(length=8), is_standard=1, frappe_app="frappe"
			)
			sibling = make_studio_app(
				app_name="sibling-" + frappe.generate_hash(length=8), is_standard=1, frappe_app="frappe"
			)
			components_folder = os.path.join(get_export_folder("frappe", owner.name), "components")
			os.makedirs(components_folder, exist_ok=True)
			with open(os.path.join(components_folder, "PosHeader.vue"), "w") as f:
				f.write("<template><header /></template>")

			found = get_custom_vue_components("frappe", owner.name)
			self.assertEqual([c["component_name"] for c in found], ["PosHeader"])
			self.assertEqual(get_custom_vue_components("frappe", sibling.name), [])

	def test_discovery_endpoints_accept_only_installed_apps(self):
		self.assertRaises(frappe.ValidationError, get_custom_vue_components, "os", "any-app")
		self.assertRaises(frappe.ValidationError, get_studio_page_scripts, "os")

	def test_file_requests_stay_inside_an_exported_app(self):
		with exports_in_tempdir(), patch.dict(frappe.conf, {"developer_mode": 1}):
			self.assertRaises(
				frappe.PermissionError,
				read_studio_file,
				"frappe",
				"../../..",
				"sites/common_site_config.json",
			)

	def test_the_build_config_cannot_be_written_from_the_editor(self):
		with exports_in_tempdir(), patch.dict(frappe.conf, {"developer_mode": 1}):
			app = make_studio_app(
				app_name="cfg-" + frappe.generate_hash(length=8), is_standard=1, frappe_app="frappe"
			)
			for file_path in ("tailwind.config.js", "Tailwind.Config.js", "tailwind.config.ts"):
				for call in (
					lambda: write_studio_file("frappe", app.name, file_path, "module.exports = {}"),
					lambda: create_studio_file("frappe", app.name, file_path),
				):
					self.assertRaises(frappe.ValidationError, call)

	def test_one_module_cannot_hold_a_typescript_and_a_javascript_file(self):
		with exports_in_tempdir(), patch.dict(frappe.conf, {"developer_mode": 1}):
			app = make_studio_app(
				app_name="dup-" + frappe.generate_hash(length=8), is_standard=1, frappe_app="frappe"
			)
			write_studio_file("frappe", app.name, "utils/format.ts", "export const one = 1\n")
			create_studio_file("frappe", app.name, "utils/helpers.ts")
			for call in (
				lambda: write_studio_file("frappe", app.name, "utils/format.js", "export const two = 2\n"),
				lambda: create_studio_file("frappe", app.name, "utils/format.js"),
				lambda: rename_studio_file("frappe", app.name, "utils/helpers.ts", "utils/format.js"),
			):
				with self.assertRaises(frappe.ValidationError) as refused:
					call()
				self.assertIn("Keep only one", str(refused.exception))

			create_studio_file("frappe", app.name, "utils/format.css")
			rename_studio_file("frappe", app.name, "utils/format.ts", "utils/format.js")
			self.assertEqual(
				read_studio_file("frappe", app.name, "utils/format.js")["content"], "export const one = 1\n"
			)

	def test_the_file_explorer_reaches_a_database_app_without_developer_mode(self):
		app = make_studio_app(app_name="store-" + frappe.generate_hash(length=8))
		with patch.dict(frappe.conf, {"developer_mode": 0}):
			create_studio_file("", app.name, "utils/format.js")
			write_studio_file("", app.name, "utils/format.js", "export const one = 1\n")
			self.assertEqual(
				read_studio_file("", app.name, "utils/format.js")["content"], "export const one = 1\n"
			)
			self.assertEqual(list_studio_files("", app.name)[0]["path"], "utils")

		with exports_in_tempdir():
			repo_app = make_studio_app(
				app_name="repo-" + frappe.generate_hash(length=8), is_standard=1, frappe_app="frappe"
			)
			with patch.dict(frappe.conf, {"developer_mode": 0}):
				self.assertRaises(frappe.ValidationError, list_studio_files, "frappe", repo_app.name)

	def test_app_files_are_served_only_to_someone_who_may_see_the_app(self):
		app = make_studio_app(app_name="served-" + frappe.generate_hash(length=8))
		write_studio_file("", app.name, "utils.js", "export const one = 1\n")

		served = get_app_files(app.name)
		self.assertEqual([file["path"] for file in served], ["utils.js"])
		self.assertEqual(served[0]["content"], "export const one = 1\n")

		with self.set_user("Guest"):
			self.assertRaises(frappe.PermissionError, get_app_files, app.name)
		make_studio_page(app.name, published=1, allow_guest=1)
		with self.set_user("Guest"):
			self.assertEqual(len(get_app_files(app.name)), 1)

	def test_an_island_app_has_its_published_pages_and_boot_data(self):
		app = make_studio_app(app_name="island-" + frappe.generate_hash(length=8), publish_as_island=1)
		make_studio_page(app.name, page_title="Board", route="/board")
		make_studio_page(app.name, page_title="Draft", route="/draft", published=0)

		with patch_boot_hook(app.name, f"{boot_contribution.__module__}.boot_contribution"):
			island_app = get_island_app(app.name)

		self.assertEqual(island_app["name"], app.name)
		self.assertEqual(island_app["route"], app.route)
		self.assertEqual([page["route"] for page in island_app["pages"]], ["/board"])
		self.assertEqual(island_app["boot"], boot_contribution())

	def test_an_island_app_needs_a_published_page_and_the_island_setting(self):
		app = make_studio_app(app_name="island-" + frappe.generate_hash(length=8), publish_as_island=1)
		page = make_studio_page(app.name, published=0)
		viewer = frappe.get_doc(doctype="User", email="viewer@example.com", first_name="Viewer").insert()

		with self.set_user(viewer.name):
			self.assertRaises(frappe.PermissionError, get_island_app, app.name)
			page.db_set("published", 1)
			self.assertEqual(get_island_app(app.name)["name"], app.name)
			app.db_set("publish_as_island", 0)
			self.assertRaises(frappe.PermissionError, get_island_app, app.name)

	def test_a_database_app_cannot_store_source_the_browser_cannot_run(self):
		app = make_studio_app(app_name="vue-" + frappe.generate_hash(length=8))
		for file_path in ("components/Card.vue", "stores/catalog.ts"):
			with self.assertRaises(frappe.ValidationError, msg=file_path) as refused:
				write_studio_file("", app.name, file_path, "export const one = 1\n")
			self.assertIn("repository", str(refused.exception))
		self.assertEqual(get_app_files(app.name), [])

	def test_only_an_editor_can_enumerate_components_on_disk(self):
		with self.set_user("Guest"):
			self.assertRaises(frappe.PermissionError, get_custom_vue_components, "frappe", "any-app")

	def test_a_repository_app_serves_no_files_to_the_browser(self):
		with exports_in_tempdir():
			app = make_studio_app(
				app_name="built-" + frappe.generate_hash(length=8), is_standard=1, frappe_app="frappe"
			)
			self.assertEqual(get_app_files(app.name), [])

	def test_a_component_script_file_updates_its_component(self):
		with exports_in_tempdir():
			component, page, script_path = export_scripted_component()
			location = ("frappe", page.studio_app, f"studio_components/{component.name}.js")
			self.assertEqual(
				get_studio_component_scripts("frappe", page.studio_app),
				[{"component_id": component.name, "file_path": script_path}],
			)

			write_studio_file(*location, "export default { props: { open: Boolean } }\n")
			script = frappe.db.get_value("Studio Component", component.name, "script")
			self.assertEqual(script, "export default { props: { open: Boolean } }\n")

			delete_studio_file(*location)
			self.assertIsNone(frappe.db.get_value("Studio Component", component.name, "script"))
			self.assertEqual(get_studio_component_scripts("frappe", page.studio_app), [])
