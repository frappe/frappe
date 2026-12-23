# Copyright (c) 2024, Frappe Technologies Pvt Ltd and Contributors
# See license.txt

import json
import os
import shutil
import tempfile
from contextlib import contextmanager
from unittest.mock import patch

import frappe
from frappe.studio.api import get_island_app
from frappe.studio.build import (
	StudioAppBuilder,
	StudioAppBuildError,
	get_published_custom_apps,
	get_router_file,
)
from frappe.studio.doctype.studio_app.studio_app import StudioApp, get_desktop_apps
from frappe.studio.files import read_db_file, write_db_file
from frappe.studio.islands import get_island_assets
from frappe.studio.utils import get_exported_app_name, read_exported_app
from frappe.tests import IntegrationTestCase
from frappe.utils import get_files_path, set_request
from frappe.utils.island import get_ui_islands
from frappe.website.serve import get_response


class TestStudioApp(IntegrationTestCase):
	def test_studio_app_creation(self):
		app = make_studio_app(app_title="My Build App", app_name="my-build-app")
		self.assertEqual(app.app_title, "My Build App")
		self.assertEqual(app.route, "my-build-app")

	def test_router_file_moves_between_the_database_and_the_repository(self):
		with exports_in_tempdir():
			app = make_studio_app(app_title="Routed Custom App", app_name="routed-custom-app")
			write_db_file(app.name, "router.js", ROUTER_FILE_SOURCE)
			context = get_renderer_context(app)
			self.assertTrue(context.is_db_app)
			self.assertIsNone(context.router_file)

			app.enable_app_export("frappe")
			app.reload()
			router_path = os.path.join(app.get_folder_path(), "router.js")
			self.assertEqual(frappe.read_file(router_path), ROUTER_FILE_SOURCE)
			self.assertEqual(read_db_file(app.name, "router.js"), None)

			context = get_renderer_context(app)
			self.assertFalse(context.is_db_app)
			self.assertEqual(context.router_file, router_path)
			with patch.dict(frappe.conf, {"developer_mode": 0}):
				self.assertIsNone(get_renderer_context(app).router_file)

			app.disable_app_export()
			self.assertEqual(read_db_file(app.name, "router.js"), ROUTER_FILE_SOURCE)

	def test_a_database_app_renders_through_the_browser_runtime(self):
		app = make_studio_app(app_title="Shop Demo", app_name="shop-demo")
		make_studio_page(app.name, page_title="Board", route="/board", published=1)
		write_db_file(app.name, "utils.js", "export const price = 1\n")

		app.reload()
		self.assertIsNone(app.get_assets_from_manifest())

		gate = "frappe.studio.doctype.studio_app.studio_app.can_build_bundle"
		with patch(gate, return_value=True):
			html = get_website_response("shop-demo/board").get_data(as_text=True)
		self.assertIn("window.is_db_app = true", html)
		self.assertIn("/assets/frappe/studio/", html)
		self.assertIn("Could not find app assets", html)

		with patch(gate, return_value=False):
			html = get_website_response("shop-demo/board").get_data(as_text=True)
		self.assertNotIn("Could not find app assets", html)

	def test_an_island_routes_between_the_published_pages(self):
		app = make_studio_app(app_title="Island App", app_name="island-app", publish_as_island=1)
		make_studio_page(app.name, page_title="Board", route="/board")
		make_studio_page(app.name, page_title="Draft", route="/draft", published=0)

		island_app = get_island_app(app.name)

		self.assertEqual(island_app["route"], "island-app")
		self.assertEqual([page["route"] for page in island_app["pages"]], ["/board"])

	def test_an_island_gets_the_apps_boot_data(self):
		app = make_studio_app(app_title="Booted Island", app_name="booted-island", publish_as_island=1)
		make_studio_page(app.name, page_title="Board", route="/board")

		with patch_boot_hook(app.name, f"{__name__}.boot_contribution"):
			self.assertEqual(get_island_app(app.name)["boot"], {"roles": ["Customer"]})

	def test_an_island_requires_a_published_page_for_users_without_page_read_permission(self):
		app = make_studio_app(app_title="Private Island", app_name="private-island", publish_as_island=1)
		page = make_studio_page(app.name, published=0)
		user = frappe.get_doc(
			{
				"doctype": "User",
				"email": "island-viewer@example.com",
				"first_name": "Island Viewer",
				"send_welcome_email": 0,
			}
		).insert()

		with patch.object(frappe.local, "session", frappe._dict(frappe.session)), self.set_user(user.name):
			self.assertFalse(frappe.has_permission("Studio Page", ptype="read"))
			with self.assertRaises(frappe.PermissionError):
				get_island_app(app.name)

			page.db_set("published", 1)
			island_app = get_island_app(app.name)
			self.assertEqual(island_app["name"], app.name)
			self.assertEqual([item["name"] for item in island_app["pages"]], [page.name])

			app.db_set("publish_as_island", 0)
			with self.assertRaises(frappe.PermissionError):
				get_island_app(app.name)

	def test_an_app_published_as_an_island_resolves_to_its_build(self):
		app = make_built_island(self, "built-island")

		self.assertEqual(
			get_island_assets("frappe.studio.built-island"),
			{
				"js": "/files/app_builds/built-island/assets/studioIsland-1.js",
				"css": "/files/app_builds/built-island/assets/style-1.host.css",
			},
		)
		self.assertNotIn("frappe.studio.built-island", get_ui_islands())

		app.db_set("publish_as_island", 0)
		self.assertIsNone(get_island_assets("frappe.studio.built-island"))

	def test_an_app_without_published_pages_is_not_an_island(self):
		make_built_island(self, "unpublished-island", published=0)

		self.assertIsNone(get_island_assets("frappe.studio.unpublished-island"))

	def test_an_island_app_that_is_not_rebuilt_yet_is_not_an_island_and_logs_no_error(self):
		app = make_built_island(self, "renderer-only")
		write_build_manifest(
			app, {"renderer-renderer-only.js": {"file": "assets/renderer.js", "isEntry": True}}
		)
		errors = len(frappe.get_all("Error Log", pluck="name"))

		self.assertIsNone(get_island_assets("frappe.studio.renderer-only"))
		self.assertEqual(len(frappe.get_all("Error Log", pluck="name")), errors)

	def test_only_a_studio_island_name_resolves(self):
		make_built_island(self, "named-island")

		self.assertIsNone(get_island_assets("named-island"))
		self.assertIsNone(get_island_assets("frappe.studio.no-such-studio-app"))

	def test_app_favicon(self):
		app = make_studio_app(app_title="Favicon App", app_name="favicon-app")
		self.assertIn('href="/assets/frappe/studio/favicon.png"', render_app_template(app))

		app.favicon = "/files/favicon-app.png"
		self.assertIn('href="/files/favicon-app.png"', render_app_template(app))

	def test_folder_name_is_part_of_the_app_data_and_not_of_its_file(self):
		with exports_in_tempdir():
			app = make_studio_app(
				app_name="folder-" + frappe.generate_hash(length=10), is_standard=1, frappe_app="frappe"
			)
			make_studio_page(app.name)
			folder = app.get_folder_path()
			self.assertEqual(app.as_dict().folder_name, os.path.basename(folder))
			exported = frappe.parse_json(frappe.read_file(os.path.join(folder, f"{app.folder_name}.json")))
			self.assertNotIn("folder_name", exported)

	def test_rename_keeps_exported_files(self):
		with exports_in_tempdir():
			app, page = make_exported_app_with_files("rename-me")
			old_folder = app.get_folder_path()

			frappe.rename_doc("Studio App", app.name, "renamed-app")

			app = frappe.get_doc("Studio App", "renamed-app")
			page.reload()
			self.assertEqual(app.app_name, "renamed-app")
			self.assertFalse(os.path.exists(old_folder))
			self.assert_exported_files_kept(app, page)
			self.assertTrue(os.path.exists(os.path.join(app.get_folder_path(), "renamed_app.json")))
			self.assertFalse(os.path.exists(os.path.join(app.get_folder_path(), "rename_me.json")))
			exported_page = json.loads(frappe.read_file(page.get_folder_path(with_filename=True)))
			self.assertEqual(exported_page["studio_app"], "renamed-app")

	def test_changing_the_frappe_app_moves_the_export_folder(self):
		with exports_in_tempdir():
			app, page = make_exported_app_with_files("moving-app")
			old_folder = app.get_folder_path()

			installed = [*frappe.get_installed_apps(), "other_app"]
			with patch("frappe.get_installed_apps", return_value=installed):
				app.enable_app_export("other_app")

			page.reload()
			self.assertFalse(os.path.exists(old_folder))
			self.assert_exported_files_kept(app, page)

	def assert_exported_files_kept(self, app, page):
		router_path = os.path.join(app.get_folder_path(), "router.js")
		self.assertEqual(frappe.read_file(router_path), ROUTER_FILE_SOURCE)
		self.assertEqual(frappe.read_file(page.get_script_file_path()), "console.log('kept')")
		extra_file = os.path.join(app.get_folder_path(), "Extra.vue")
		self.assertEqual(frappe.read_file(extra_file), "<template>kept</template>")

	def test_rename_keeps_the_app_json_when_the_names_scrub_the_same(self):
		with exports_in_tempdir():
			app = make_studio_app(app_title="Dashed App", app_name="dashed-app")
			app.enable_app_export("frappe")

			frappe.rename_doc("Studio App", app.name, "dashed_app")

			app = frappe.get_doc("Studio App", "dashed_app")
			self.assertTrue(os.path.exists(os.path.join(app.get_folder_path(), "dashed_app.json")))

	def test_the_frappe_app_must_be_installed(self):
		with exports_in_tempdir():
			self.assertRaises(
				frappe.ValidationError,
				make_studio_app,
				app_name="pkg-" + frappe.generate_hash(length=8),
				is_standard=1,
				frappe_app="os",
			)

	def test_export_refuses_a_folder_that_is_not_a_studio_app(self):
		with exports_in_tempdir():
			app = make_studio_app(app_title="Frontend", app_name="frontend")
			os.makedirs(app.get_folder_path(frappe_app="frappe"))

			self.assertRaises(frappe.ValidationError, app.enable_app_export, "frappe")

	def test_exported_apps_cannot_be_changed_outside_developer_mode(self):
		app = make_studio_app(app_title="Deployed App", app_name="deployed-app")
		app.db_set({"is_standard": 1, "frappe_app": "frappe"})
		with patch.dict(frappe.conf, {"developer_mode": 0}):
			self.assertRaises(
				frappe.ValidationError, frappe.rename_doc, "Studio App", app.name, "deployed-renamed"
			)
			app.app_title = "Edited App"
			self.assertRaises(frappe.PermissionError, app.save)
			app.reload().is_standard = 0
			self.assertRaises(frappe.PermissionError, app.save)
			self.assertRaises(frappe.PermissionError, frappe.delete_doc, "Studio App", app.name)

			with patch.dict(frappe.flags, {"in_import": True}):
				app.reload().app_title = "Synced App"
				app.save()

	def test_validate_app_name(self):
		app = make_studio_app(app_title="Valid App", app_name="valid-app")
		for name in ("Has Space", "UPPER", "a/b"):
			self.assertRaises(frappe.ValidationError, make_studio_app, app_title="Invalid", app_name=name)
			self.assertRaises(frappe.ValidationError, frappe.rename_doc, "Studio App", app.name, name)

		self.assertEqual(make_studio_app(app_title="Café (v2)!", app_name=None).name, "café-v2")

	def test_studio_app_boot(self):
		app = unsaved_studio_app("boot-app")
		with patch_boot_hook(app.name, f"{__name__}.boot_contribution"):
			self.assertEqual(app.get_boot(), {"roles": ["Customer"]})

	def test_boot_drops_a_failing_contributor(self):
		app = unsaved_studio_app("broken-boot-app")
		with (
			patch_boot_hook(app.name, f"{__name__}.failing_contribution"),
			patch("frappe.log_error") as log_error,
		):
			self.assertEqual(app.get_boot(), {})
		log_error.assert_called_once_with(title=f"studio_app_boot failed for {app.name}")

	def test_a_template_extends_the_app_page(self):
		context = get_renderer_context(make_studio_app(app_title="Listed App", app_name="listed-app"))
		for parent in ("app_renderer.html", "studio_renderer.html"):
			with self.subTest(parent=parent):
				html = frappe.render_template(
					f'{{% extends "templates/generators/{parent}" %}}'
					"{% block title %}Acme{% endblock %}"
					'{% block head %}<meta name="description" content="A partner">{% endblock %}'
					"{% block app %}<h1>Acme</h1>{% endblock %}",
					context,
				)
				self.assertIn("<title>Acme</title>", html)
				head = html.split("</head>")[0]
				self.assertIn('<meta name="description" content="A partner">', head)
				self.assertIn('<div id="app" class="h-full"><h1>Acme</h1></div>', html)
				self.assertIn('window.app_name = "listed-app"', html)

	def test_serves_only_apps_with_published_pages(self):
		served_app = make_studio_app(app_title="Served App", app_name="served-app")
		make_studio_page(served_app.name, published=1, allow_guest=1)
		draft_app = make_studio_app(app_title="Draft App", app_name="draft-app")
		make_studio_page(draft_app.name, published=0)

		self.assertTrue(served_app.is_website_published())
		self.assertFalse(draft_app.is_website_published())
		desktop_apps = [app.name for app in get_desktop_apps()]
		self.assertIn(served_app.name, desktop_apps)
		self.assertNotIn(draft_app.name, desktop_apps)
		with self.set_user("Guest"):
			self.assertEqual(get_website_response(served_app.route).status_code, 200)
			self.assertEqual(get_website_response(draft_app.route).status_code, 404)
			# a path no renderer owns must still resolve, not fail on a Studio App lookup
			self.assertEqual(get_website_response("login").status_code, 200)

	def test_show_on_desktop_off_keeps_a_served_app_off_the_desktop(self):
		app = make_studio_app(app_title="Hidden App", app_name="hidden-app")
		make_studio_page(app.name, published=1, allow_guest=1)
		self.assertIn(app.name, [row.name for row in get_desktop_apps()])

		app.db_set("show_on_desktop", 0)
		self.assertNotIn(app.name, [row.name for row in get_desktop_apps()])
		self.assertTrue(app.is_website_published())


class TestStudioAppBuilder(IntegrationTestCase):
	"""Tests build orchestration."""

	def test_the_builder_reads_the_folder_the_export_writes(self):
		# real path resolution, no tempdir mock: exports land in scrubbed folders
		app = make_studio_app(app_title="Dash Build App", app_name="dash-build-app")
		app.frappe_app = "frappe"
		self.assertTrue(app.get_folder_path().endswith(os.path.join("studio", "dash_build_app")))
		builder = StudioAppBuilder(app.name, is_standard=True, frappe_app="frappe")
		self.assertEqual(builder.get_app_folder(), app.get_folder_path())

	def test_bench_build_reads_the_app_name_from_the_app_json(self):
		with exports_in_tempdir():
			app, _page = make_exported_app_with_files("dashed-build")
			folder = app.get_folder_path()
			self.assertEqual(os.path.basename(folder), "dashed_build")
			self.assertEqual(get_exported_app_name(folder), "dashed-build")
			self.assertEqual(get_router_file("frappe", app.name), os.path.join(folder, "router.js"))

	def test_build_fails_when_the_export_folder_is_missing(self):
		with exports_in_tempdir():
			builder = StudioAppBuilder("missing-app", is_standard=True, frappe_app="frappe")
			self.assertRaises(StudioAppBuildError, builder.build)

	def test_extracts_nested_children_components(self):
		app = make_studio_app(app_title="Nested App", app_name="nested-app")
		blocks = json.dumps(
			[
				{
					"componentName": "Alert",
					"children": [
						{"componentName": "Badge", "children": []},
						{
							"componentName": "div",
							"children": [{"componentName": "Avatar", "children": []}],
						},
					],
				}
			]
		)
		make_studio_page(app.name, page_title="Nested Page", blocks=blocks, published=1)

		builder = StudioAppBuilder(app.name, is_standard=False)
		builder.get_app_components()
		self.assertIn("Alert", builder.components)
		self.assertIn("Badge", builder.components)
		self.assertIn("Avatar", builder.components)
		self.assertNotIn("div", builder.components)

	def test_extracts_components_from_slots(self):
		app = make_studio_app(app_title="Slot App", app_name="slot-app")
		blocks = json.dumps(
			[
				{
					"componentName": "Dialog",
					"children": [],
					"componentSlots": {
						"default": {
							"slotContent": [
								{"componentName": "TextInput", "children": []},
							]
						}
					},
				}
			]
		)
		make_studio_page(app.name, page_title="Slot Page", blocks=blocks, published=1)

		builder = StudioAppBuilder(app.name, is_standard=False)
		builder.get_app_components()
		self.assertIn("Dialog", builder.components)
		self.assertIn("TextInput", builder.components)

	def test_skips_native_html_elements(self):
		app = make_studio_app(app_title="Native Element App", app_name="native-element-app")
		blocks = json.dumps(
			[
				{
					"componentName": "TextInput",
					"children": [],
					"componentSlots": {
						"prefix": {
							"slotContent": [
								{
									"componentName": "span",
									"originalElement": "span",
									"classes": ["lucide-search"],
								},
							]
						}
					},
				}
			]
		)
		make_studio_page(app.name, page_title="Native Element Page", blocks=blocks, published=1)

		builder = StudioAppBuilder(app.name, is_standard=False)
		builder.get_app_components()
		self.assertEqual(builder.components, {"TextInput"})

	def test_extracts_h_function_components(self):
		"""h(ComponentName, ...) calls in blocks string should be extracted."""
		app = make_studio_app(app_title="H Func App", app_name="h-func-app")
		blocks = json.dumps(
			[
				{
					"componentName": "div",
					"children": [],
					"render": 'h(Alert, {}, [h(Button, { label: "OK" }), h(Badge, { text: "New" })])',
				}
			]
		)
		make_studio_page(app.name, page_title="H Func Page", blocks=blocks, published=1)

		builder = StudioAppBuilder(app.name, is_standard=False)
		builder.get_app_components()
		self.assertIn("Alert", builder.components)
		self.assertIn("Button", builder.components)
		self.assertIn("Badge", builder.components)

	def test_extracts_components_from_multiple_pages(self):
		app = make_studio_app(app_title="Multi Page App", app_name="multi-page-app")
		blocks_1 = json.dumps([{"componentName": "Alert", "children": []}])
		blocks_2 = json.dumps([{"componentName": "Avatar", "children": []}])
		make_studio_page(app.name, page_title="Page One", route="/page-one", blocks=blocks_1, published=1)
		make_studio_page(app.name, page_title="Page Two", route="/page-two", blocks=blocks_2, published=1)

		builder = StudioAppBuilder(app.name, is_standard=False)
		builder.get_app_components()
		self.assertIn("Alert", builder.components)
		self.assertIn("Avatar", builder.components)

	def test_ignores_unpublished_pages(self):
		app = make_studio_app(app_title="Unpub Pages App", app_name="unpub-pages-app")
		blocks = json.dumps([{"componentName": "Calendar", "children": []}])
		make_studio_page(app.name, page_title="Draft Page", blocks=blocks, published=0)

		builder = StudioAppBuilder(app.name, is_standard=False)
		result = builder.get_app_components()
		self.assertNotIn("Calendar", builder.components)
		self.assertEqual(result, set())

	def test_get_published_custom_apps(self):
		app = make_studio_app(app_title="Published Custom", app_name="published-custom")
		blocks = json.dumps([{"componentName": "Alert", "children": []}])
		make_studio_page(app.name, page_title="Pub Page", blocks=blocks, published=1)

		unpublished_app = make_studio_app(app_title="Unpublished Custom", app_name="unpublished-custom")
		make_studio_page(unpublished_app.name, page_title="Unp Page", published=0)

		standard_app = make_studio_app(app_title="Standard Excluded", app_name="standard-excluded")
		blocks = json.dumps([{"componentName": "Alert", "children": []}])
		make_studio_page(standard_app.name, page_title="Std Page", blocks=blocks, published=1)
		standard_app.db_set({"is_standard": 1, "frappe_app": "frappe"})

		result = get_published_custom_apps()
		self.assertIn(app.name, result)
		self.assertNotIn(unpublished_app.name, result)
		self.assertNotIn(standard_app.name, result)

	def test_get_app_components_from_files(self):
		"""Create temp JSON files mimicking an exported app and verify component extraction."""
		app_name = "file-test-app"
		page_data = {
			"blocks": [
				{
					"componentName": "TextEditor",
					"children": [{"componentName": "Dropdown", "children": []}],
				}
			]
		}
		# a draft page is never routed, so neither its components nor its missing ones count
		draft_data = {
			"published": 0,
			"blocks": [{"componentName": "PosHeader", "isCustomVueComponent": True, "children": []}],
		}

		with mock_studio_app_files(
			app_name, pages={"my_page": page_data, "draft": draft_data}
		) as studio_folder:
			builder = StudioAppBuilder(app_name, is_standard=True, frappe_app="frappe")
			with patch("frappe.studio.utils.get_studio_folder", return_value=studio_folder):
				builder.get_app_components_from_files()

			self.assertIn("TextEditor", builder.components)
			self.assertIn("Dropdown", builder.components)
			self.assertNotIn("PosHeader", builder.components)
			self.assertEqual(builder.missing_components, set())

	def test_get_app_components_from_files_extracts_h_function_components(self):
		app_name = "file-h-func-app"
		page_data = {
			"blocks": [
				{
					"componentName": "ListView",
					"children": [],
					"componentProps": {
						"columns": [{"prefix": "({ row }) => h(Avatar, { image: row.image })"}]
					},
				}
			]
		}

		with mock_studio_app_files(app_name, pages={"page": page_data}) as studio_folder:
			builder = StudioAppBuilder(app_name, is_standard=True, frappe_app="frappe")
			with patch("frappe.studio.utils.get_studio_folder", return_value=studio_folder):
				builder.get_app_components_from_files()

			self.assertIn("Avatar", builder.components)

	def test_get_app_components_from_files_with_string_blocks(self):
		"""Blocks stored as a JSON string (instead of list) should also be parsed."""
		app_name = "str-blocks-app"
		blocks = [{"componentName": "Alert", "children": []}]
		page_data = {"blocks": json.dumps(blocks)}

		with mock_studio_app_files(app_name, pages={"page": page_data}) as studio_folder:
			builder = StudioAppBuilder(app_name, is_standard=True, frappe_app="frappe")
			with patch("frappe.studio.utils.get_studio_folder", return_value=studio_folder):
				builder.get_app_components_from_files()

			self.assertIn("Alert", builder.components)

	def test_get_app_components_from_files_with_studio_components(self):
		"""Studio components referenced in pages should be recursively resolved from disk."""
		app_name = "studio-comp-app"
		page_data = {"blocks": [{"componentName": "MyWidget", "isStudioComponent": True, "children": []}]}
		comp_data = {
			"name": "MyWidget",
			"block": {"componentName": "Alert", "children": [{"componentName": "Badge", "children": []}]},
		}

		with mock_studio_app_files(
			app_name, pages={"page": page_data}, components={"my_widget": comp_data}
		) as studio_folder:
			builder = StudioAppBuilder(app_name, is_standard=True, frappe_app="frappe")
			with patch("frappe.studio.utils.get_studio_folder", return_value=studio_folder):
				builder.get_app_components_from_files()

			self.assertIn("Alert", builder.components)
			self.assertIn("Badge", builder.components)

	def test_build_stops_when_a_custom_component_is_missing(self):
		"""Building it anyway emits an unknown element, which renders blank with a clean console."""
		app_name = "missing-comp-app"
		page_data = {"blocks": [{"componentName": "PosHeader", "isCustomVueComponent": True, "children": []}]}

		with mock_studio_app_files(app_name, pages={"page": page_data}) as studio_folder:
			builder = StudioAppBuilder(app_name, is_standard=True, frappe_app="frappe")
			with (
				patch("frappe.studio.utils.get_studio_folder", return_value=studio_folder),
				self.assertRaises(StudioAppBuildError) as raised,
			):
				builder.build()

			self.assertIn("PosHeader", str(raised.exception))

	def test_a_custom_component_in_the_app_folder_resolves(self):
		app_name = "custom-comp-app"
		page_data = {"blocks": [{"componentName": "PosHeader", "isCustomVueComponent": True, "children": []}]}

		with mock_studio_app_files(app_name, pages={"page": page_data}) as studio_folder:
			components_folder = os.path.join(studio_folder, frappe.scrub(app_name), "components")
			os.makedirs(components_folder)
			with open(os.path.join(components_folder, "PosHeader.vue"), "w") as f:
				f.write("<template><header /></template>")

			builder = StudioAppBuilder(app_name, is_standard=True, frappe_app="frappe")
			with patch("frappe.studio.utils.get_studio_folder", return_value=studio_folder):
				builder.get_app_components_from_files()

			self.assertEqual(builder.missing_components, set())
			self.assertIn("PosHeader", builder.custom_vue_components)

	def test_collects_icons_from_pages_scripts_and_components(self):
		app = make_studio_app(app_title="Icon App", app_name="icon-app")
		component = frappe.get_doc(
			{
				"doctype": "Studio Component",
				"component_name": "IconWidget",
				"block": json.dumps({"componentName": "Button", "componentProps": {"icon": "lucide-star"}}),
			}
		).insert()
		blocks = json.dumps(
			[
				{
					"componentName": "Button",
					"componentProps": {"iconLeft": "lucide-plus", "class": "hover:lucide-arrow-up-right"},
					"children": [
						{"componentName": component.name, "isStudioComponent": True, "children": []}
					],
				}
			]
		)
		make_studio_page(
			app.name, blocks=blocks, script="const icon = ok ? 'lucide-check' : 'lucide-x'", published=1
		)

		builder = StudioAppBuilder(app.name, is_standard=False)
		builder.get_app_components()
		self.assertEqual(
			builder.icons, {"lucide-plus", "lucide-arrow-up-right", "lucide-star", "lucide-check", "lucide-x"}
		)

	def test_collects_icons_from_files(self):
		app_name = "icon-file-app"
		page_data = {
			"blocks": [
				{
					"componentName": "Button",
					"componentProps": {"icon": "lucide-house"},
					"children": [{"componentName": "FileWidget", "isStudioComponent": True, "children": []}],
				}
			]
		}
		comp_data = {
			"name": "FileWidget",
			"block": {"componentName": "Icon", "componentProps": {"icon": "lucide-bell"}},
		}

		with mock_studio_app_files(
			app_name, pages={"page": page_data}, components={"file_widget": comp_data}
		) as studio_folder:
			builder = StudioAppBuilder(app_name, is_standard=True, frappe_app="frappe")
			with patch("frappe.studio.utils.get_studio_folder", return_value=studio_folder):
				builder.get_app_components_from_files()

		self.assertEqual(builder.icons, {"lucide-house", "lucide-bell"})

	def test_passes_custom_app_pages_to_tailwind(self):
		app = make_studio_app(app_title="Tailwind App", app_name="tailwind-app")
		component = frappe.get_doc(
			{
				"doctype": "Studio Component",
				"component_name": "TailwindWidget",
				"block": json.dumps({"componentName": "Badge", "classes": ["bg-component-only"]}),
			}
		).insert()
		blocks = json.dumps(
			[
				{
					"componentName": "Button",
					"classes": ["bg-page-only"],
					"children": [
						{"componentName": component.name, "isStudioComponent": True, "children": []}
					],
				}
			]
		)
		make_studio_page(app.name, blocks=blocks, script="const tone = 'text-script-only'", published=1)

		page_sources = {}

		def read_content_file(command, **kwargs):
			# The final content argument is the temporary file containing page blocks and scripts.
			content_path = arguments(command, "--tailwind-content")[-1]
			with open(content_path) as f:
				page_sources["text"] = f.read()
			return run.return_value

		builder = StudioAppBuilder(app.name, is_standard=False)
		builder.out_dir = tempfile.mkdtemp()
		self.addCleanup(shutil.rmtree, builder.out_dir)
		with patch("frappe.studio.build.subprocess.run", side_effect=read_content_file) as run:
			run.return_value.returncode = 0
			builder.build()

		for css_class in ("bg-page-only", "bg-component-only", "text-script-only"):
			self.assertIn(css_class, page_sources["text"])

	def test_builds_a_database_app_from_its_database_files(self):
		app = make_studio_app(app_title="Stored App", app_name="stored-app")
		page = make_studio_page(app.name, script="export default function setup() {}", published=1)
		write_db_file(app.name, "router.js", "export default {}\n")
		write_db_file(app.name, "utils.js", "export const one = 1\n")

		builder = StudioAppBuilder(app.name, is_standard=False)
		builder.out_dir = tempfile.mkdtemp()
		self.addCleanup(shutil.rmtree, builder.out_dir)
		staged = {}
		with patch("frappe.studio.build.subprocess.run") as run:
			run.return_value.returncode = 0
			# Inspect temporary sources before build() removes the directory.
			run.side_effect = lambda *a, **kw: (
				staged.update(
					folder=builder.app_folder,
					utils=os.path.isfile(os.path.join(builder.app_folder, "utils.js")),
				)
				or run.return_value
			)
			builder.build()

		command = run.call_args.args[0]
		self.assertIn("--database-app", command)
		self.assertIsNone(argument(command, "--custom-components"))
		self.assertEqual(argument(command, "--router-file"), os.path.join(builder.app_folder, "router.js"))
		scripts = json.loads(argument(command, "--page-scripts"))
		self.assertEqual(scripts[0]["page_name"], page.name)
		self.assertTrue(scripts[0]["file_path"].endswith("/studio_page/test_page/test_page.js"))
		# The @app resolver requires a studio/<app>/ segment in the temporary source path.
		self.assertTrue(staged["folder"].endswith(f"/studio/{frappe.scrub(app.name)}"))
		self.assertTrue(staged["utils"])

	def test_passes_the_app_folder_to_tailwind(self):
		builder = StudioAppBuilder("folder-app", is_standard=True, frappe_app="frappe")
		with (
			mock_studio_app_files(
				"folder-app", pages={"page": {"blocks": [{"componentName": "Button"}]}}
			) as studio_folder,
			patch("frappe.studio.utils.get_studio_folder", return_value=studio_folder),
			patch("frappe.studio.build.subprocess.run") as run,
			patch("frappe.studio.build.os.makedirs"),
		):
			run.return_value.returncode = 0
			builder.build()

		app_folder = os.path.join(studio_folder, "folder_app")
		self.assertEqual(argument(run.call_args.args[0], "--app-folder"), app_folder)
		self.assertIn(f"{app_folder}/**/*.{{vue,js,ts,jsx,tsx,json}}", run.call_args.args[0])

	def test_builds_css_for_the_app_tailwind_config(self):
		"""Classes in files the app's tailwind.config.js points at, or safelists, reach the built
		CSS; files outside the app that the config doesn't list stay out."""
		page = {"blocks": [{"componentName": "Button", "children": []}]}
		with (
			mock_studio_app_files("tailwind-app", pages={"page": page}) as studio_folder,
			patch("frappe.studio.utils.get_studio_folder", return_value=studio_folder),
		):
			frappe_app = os.path.dirname(studio_folder)
			write_file(os.path.join(frappe_app, "shared", "Shared.vue"), '<p class="tracking-[0.111em]" />')
			write_file(os.path.join(frappe_app, "desk", "Desk.vue"), '<p class="tracking-[0.222em]" />')
			write_file(
				os.path.join(studio_folder, "tailwind_app", "tailwind.config.js"),
				'export default { content: ["../../shared/**/*.vue"], safelist: ["tracking-[0.333em]"] }',
			)
			builder = StudioAppBuilder("tailwind-app", is_standard=True, frappe_app="frappe")
			builder.out_dir = tempfile.mkdtemp()
			self.addCleanup(shutil.rmtree, builder.out_dir)
			builder.build()

		css = get_built_css(builder.out_dir)
		built = {marker for marker in ("111", "222", "333") if rf"tracking-\[0\.{marker}em\]" in css}
		self.assertEqual(built, {"111", "333"})

	def test_only_an_app_published_as_an_island_gets_an_island_build(self):
		page = {"blocks": [{"componentName": "Button", "children": []}]}
		for publish_as_island in (0, 1):
			with (
				self.subTest(publish_as_island=publish_as_island),
				mock_studio_app_files(
					"island-build", pages={"page": page}, publish_as_island=publish_as_island
				) as studio_folder,
				patch("frappe.studio.utils.get_studio_folder", return_value=studio_folder),
			):
				builder = StudioAppBuilder("island-build", is_standard=True, frappe_app="frappe")
				builder.out_dir = tempfile.mkdtemp()
				self.addCleanup(shutil.rmtree, builder.out_dir)
				builder.build()

				manifest = json.loads(
					frappe.read_file(os.path.join(builder.out_dir, ".vite", "manifest.json"))
				)
				entries = {chunk["name"] for chunk in manifest.values() if chunk.get("isEntry")}
				host_css = [
					name
					for name in os.listdir(os.path.join(builder.out_dir, "assets"))
					if name.endswith(".host.css")
				]
				self.assertEqual("studioIsland" in entries, bool(publish_as_island))
				self.assertIn("studioRenderer", entries)
				self.assertEqual(len(host_css), publish_as_island)

	def test_a_database_app_published_as_an_island_builds_one(self):
		app = make_studio_app(app_title="Stored Island", app_name="stored-island", publish_as_island=1)
		make_studio_page(app.name, script="export default function setup() {}", published=1)

		for publish_as_island in (1, 0):
			app.db_set("publish_as_island", publish_as_island)
			builder = StudioAppBuilder(app.name, is_standard=False)
			builder.out_dir = tempfile.mkdtemp()
			self.addCleanup(shutil.rmtree, builder.out_dir)
			with patch("frappe.studio.build.subprocess.run") as run:
				run.return_value.returncode = 0
				builder.build()
			self.assertEqual("--island" in run.call_args.args[0], bool(publish_as_island))

	def test_the_export_carries_the_island_setting(self):
		with exports_in_tempdir():
			app, _page = make_exported_app_with_files("exported-island")
			app.publish_as_island = 1
			app.save()
			self.assertEqual(read_exported_app(app.get_folder_path())["publish_as_island"], 1)

	def test_component_names_reach_the_build_as_plain_arguments(self):
		builder = StudioAppBuilder("shell-app", is_standard=False)
		builder.components = {"A$(id)", "Button"}
		with patch("frappe.studio.build.subprocess.run") as run, patch("frappe.studio.build.os.makedirs"):
			run.return_value.returncode = 0
			builder._run_vite_build()
		self.assertEqual(argument(run.call_args.args[0], "--components"), "A$(id),Button")
		self.assertFalse(run.call_args.kwargs.get("shell"))

	def test_builds_an_app_whose_pages_use_only_custom_components(self):
		builder = StudioAppBuilder("custom-only-app", is_standard=True, frappe_app="frappe")
		builder.custom_vue_components = {"Chart": "/bench/apps/frappe/studio/custom-only-app/Chart.vue"}
		with patch("frappe.studio.build.subprocess.run") as run, patch("frappe.studio.build.os.makedirs"):
			run.return_value.returncode = 0
			builder._run_vite_build()
		self.assertEqual(argument(run.call_args.args[0], "--components"), "")
		self.assertIn("Chart", argument(run.call_args.args[0], "--custom-components"))

		builder.custom_vue_components = {}
		with patch("frappe.studio.build.subprocess.run") as run, patch("frappe.studio.build.os.makedirs"):
			builder._run_vite_build()
		run.assert_not_called()

	def test_passes_only_the_used_icons_to_the_build(self):
		builder = StudioAppBuilder("icon-cli-app", is_standard=False)
		builder.components = {"Button"}
		builder.icons = {"lucide-x", "lucide-check"}

		with patch("frappe.studio.build.subprocess.run") as run, patch("frappe.studio.build.os.makedirs"):
			run.return_value.returncode = 0
			builder._run_vite_build()
		self.assertEqual(argument(run.call_args.args[0], "--icons"), "lucide-check,lucide-x")

		builder.icons = set()
		with patch("frappe.studio.build.subprocess.run") as run, patch("frappe.studio.build.os.makedirs"):
			run.return_value.returncode = 0
			builder._run_vite_build()
		self.assertNotIn("--icons", run.call_args.args[0])

	def test_passes_the_router_file_to_the_build(self):
		builder = StudioAppBuilder("routed-app", is_standard=True, frappe_app="frappe")
		builder.components = {"Button"}
		with (
			mock_studio_app_files("routed-app", router="{}") as studio_folder,
			patch("frappe.studio.utils.get_studio_folder", return_value=studio_folder),
		):
			self.assertEqual(
				get_router_file("frappe", "routed-app"),
				os.path.join(studio_folder, "routed_app", "router.js"),
			)
			builder.router_file = get_router_file("frappe", "routed-app")
			with patch("frappe.studio.build.subprocess.run") as run, patch("frappe.studio.build.os.makedirs"):
				run.return_value.returncode = 0
				builder._run_vite_build()
			self.assertEqual(argument(run.call_args.args[0], "--router-file"), builder.router_file)

		# a bench path with spaces must reach vite as one argument
		builder.router_file = "/Users/me/my bench/apps/frappe/studio/routed-app/router.js"
		with patch("frappe.studio.build.subprocess.run") as run, patch("frappe.studio.build.os.makedirs"):
			run.return_value.returncode = 0
			builder._run_vite_build()
		self.assertEqual(argument(run.call_args.args[0], "--router-file"), builder.router_file)

		with (
			mock_studio_app_files("routed-app") as studio_folder,
			patch("frappe.studio.utils.get_studio_folder", return_value=studio_folder),
		):
			self.assertIsNone(get_router_file("frappe", "routed-app"))

	def test_build_paths_for_standard_app(self):
		app_name = "standard-app"
		builder = StudioAppBuilder(app_name, is_standard=True, frappe_app="frappe")

		self.assertIn("public/app_builds", builder.out_dir)
		self.assertEqual(builder.base, f"/assets/frappe/app_builds/{app_name}/")

	def test_build_paths_for_custom_app(self):
		app_name = "custom-app"
		builder = StudioAppBuilder(app_name, is_standard=False)

		expected_files_path = os.path.abspath(get_files_path("app_builds", app_name))
		self.assertEqual(builder.out_dir, expected_files_path)
		self.assertEqual(builder.base, f"/files/app_builds/{app_name}/")

	def test_build_resolves_framework_ui(self):
		"""A bench never installs ui/node_modules, so @framework/ui's own dependencies
		(marked, leaflet, …) must resolve from Studio's node_modules in app builds.
		A dependency that does not resolve fails the build."""
		app = make_studio_app(app_title="Framework UI App", app_name="framework-ui-app")
		blocks = json.dumps([{"componentName": "FormLayout", "children": []}])
		make_studio_page(app.name, page_title="Form Page", blocks=blocks, published=1)

		builder = StudioAppBuilder(app.name, is_standard=False)
		builder.out_dir = tempfile.mkdtemp()
		self.addCleanup(shutil.rmtree, builder.out_dir)
		builder.build()

		self.assertIn("FormLayout", builder.components)


ROUTER_FILE_SOURCE = """export default {
	extendRoute(route) {
		if (route.name === "Board") route.alias = "/tasks"
	},
}
"""


@contextmanager
def exports_in_tempdir():
	"""Exports of every app land in a temp dir."""

	def source_path(app, *path):
		# mirror the real resolution: every part it joins is scrubbed (`my-app` exports to studio/my_app)
		return os.path.join(tmpdir, app, *(frappe.scrub(part) for part in path))

	with (
		tempfile.TemporaryDirectory() as tmpdir,
		patch("frappe.get_app_source_path", side_effect=source_path),
		patch.dict(frappe.conf, {"developer_mode": 1}),
	):
		yield


def get_renderer_context(app):
	context = frappe._dict()
	# get_context commits for the csrf token, which would leak the app past the test rollback
	with patch.object(frappe.db, "commit"):
		app.get_context(context)
	return context


def get_website_response(route):
	set_request(method="GET", path=route)
	with patch.object(frappe.db, "commit"):
		return get_response()


def make_exported_app_with_files(app_name):
	"""An app exported to studio with a page script, router.js and a file only the folder has."""
	app = make_studio_app(app_title=app_name.title(), app_name=app_name)
	page = make_studio_page(app.name, page_title=f"{app.app_title} Page", script="console.log('kept')")
	app.reload()  # the first page becomes the app home
	write_db_file(app.name, "router.js", ROUTER_FILE_SOURCE)
	app.enable_app_export("frappe")
	with open(os.path.join(app.get_folder_path(), "Extra.vue"), "w") as f:
		f.write("<template>kept</template>")
	return app, page


def render_app_template(app):
	return frappe.render_template(StudioApp.website.template, get_renderer_context(app))


def unsaved_studio_app(name):
	app = frappe.new_doc("Studio App")
	app.name = name
	return app


def boot_contribution():
	return {"roles": ["Customer"]}


def failing_contribution():
	raise ValueError("no boot for you")


@contextmanager
def patch_boot_hook(app_name, handler):
	get_hooks = frappe.get_hooks

	def with_boot_hook(hook=None, *args, **kwargs):
		if hook == "studio_app_boot":
			return {app_name: [handler]}
		return get_hooks(hook, *args, **kwargs)

	with patch("frappe.get_hooks", side_effect=with_boot_hook):
		yield


def make_studio_app(**kwargs):
	app = frappe.new_doc("Studio App")
	app.update(
		{
			"app_title": kwargs.get("app_title", "Test App"),
			"app_name": kwargs.get("app_name", "test-app"),
			"is_standard": kwargs.get("is_standard", 0),
			"frappe_app": kwargs.get("frappe_app", ""),
			"publish_as_island": kwargs.get("publish_as_island", 0),
		}
	)
	if "route" in kwargs:
		app.route = kwargs.get("route")
	app.insert()
	return app


def make_built_island(test, app_name, published=1):
	app = make_studio_app(app_title=app_name.title(), app_name=app_name, publish_as_island=1)
	make_studio_page(app.name, page_title="Board", route="/board", published=published)
	write_build_manifest(
		app,
		{
			f"../../../.temp-app-renderers/island-{app_name}.js": {
				"file": "assets/studioIsland-1.js",
				"isEntry": True,
			},
			"style.css": {"file": "assets/style-1.css"},
		},
	)
	test.addCleanup(shutil.rmtree, app.get_build_path(), True)
	return app


def write_build_manifest(app, manifest):
	build_path = app.get_build_path()
	write_file(os.path.join(build_path, ".vite", "manifest.json"), json.dumps(manifest))


def make_studio_page(studio_app, **kwargs):
	page = frappe.new_doc("Studio Page")
	page.update(
		{
			"studio_app": studio_app,
			"page_title": kwargs.get("page_title", "Test Page"),
			"tab_title": kwargs.get("tab_title"),
			"route": kwargs.get("route", "/test-page"),
			"blocks": kwargs.get("blocks", "[]"),
			"script": kwargs.get("script"),
			"published": kwargs.get("published", 1),
			"allow_guest": kwargs.get("allow_guest", 0),
		}
	)
	page.insert()
	return page


def write_file(path: str, text: str) -> None:
	os.makedirs(os.path.dirname(path), exist_ok=True)
	with open(path, "w") as f:
		f.write(text)


def get_built_css(out_dir: str) -> str:
	assets_dir = os.path.join(out_dir, "assets")
	css_files = [
		name for name in os.listdir(assets_dir) if name.endswith(".css") and not name.endswith(".host.css")
	]
	return "".join(frappe.read_file(os.path.join(assets_dir, name)) for name in css_files)


def argument(command: list[str], flag: str) -> str | None:
	"""The value that follows `flag` in a build command."""
	return command[command.index(flag) + 1] if flag in command else None


def arguments(command: list[str], flag: str) -> list[str]:
	"""Return the value after each occurrence of a repeated build flag."""
	return [value for index, value in enumerate(command) if index and command[index - 1] == flag]


@contextmanager
def mock_studio_app_files(app_name, pages=None, components=None, router=None, publish_as_island=0):
	tmpdir = tempfile.mkdtemp()
	try:
		studio_folder = os.path.join(tmpdir, "studio")
		# the export writes scrubbed folder names (`my-app` lives in `studio/my_app`)
		app_folder = os.path.join(studio_folder, frappe.scrub(app_name))
		page_folder = os.path.join(app_folder, "studio_page")
		os.makedirs(page_folder)
		write_file(
			os.path.join(app_folder, f"{frappe.scrub(app_name)}.json"),
			json.dumps({"name": app_name, "publish_as_island": publish_as_island}),
		)

		if router is not None:
			with open(os.path.join(app_folder, "router.js"), "w") as f:
				f.write(router)

		if pages:
			# each page is exported into its own folder holding <stem>.json (+ optional <stem>.js)
			for page_name, page_data in pages.items():
				page_dir = os.path.join(page_folder, page_name)
				os.makedirs(page_dir, exist_ok=True)
				with open(os.path.join(page_dir, f"{page_name}.json"), "w") as f:
					json.dump({"published": 1, **page_data}, f)

		if components:
			comp_folder = os.path.join(app_folder, "studio_components")
			os.makedirs(comp_folder)
			for comp_name, comp_data in components.items():
				with open(os.path.join(comp_folder, f"{comp_name}.json"), "w") as f:
					json.dump(comp_data, f)

		yield studio_folder
	finally:
		shutil.rmtree(tmpdir)
