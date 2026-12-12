# Copyright (c) 2024, Frappe Technologies Pvt Ltd and Contributors
# See license.txt

import os
from unittest.mock import patch

import frappe
from frappe.studio import files
from frappe.studio.doctype.studio_app.studio_app import StudioAppRenderer
from frappe.studio.doctype.studio_app.test_studio_app import (
	exports_in_tempdir,
	make_studio_app,
	make_studio_page,
)
from frappe.studio.doctype.studio_page.copy_paste_handler import (
	create_missing_dependencies,
	duplicate_page,
	paste_data_source,
	paste_page,
)
from frappe.studio.doctype.studio_page.studio_page import get_page, keep_variant
from frappe.studio.export import remove_empty_values
from frappe.studio.tests.test_permissions import make_studio_user
from frappe.tests import IntegrationTestCase
from frappe.tests.utils import delete_docs_if_committed

PAGE_SCRIPT = "export function setup() { return { greeting: 'hi' } }"
TODO_RESOURCE = {
	"resource_type": "Document List",
	"resource_name": "todos",
	"document_type": "ToDo",
	"fields": '["name"]',
}


def make_component(component_name: str, block: dict | None = None, inputs: list[dict] | None = None):
	component = frappe.new_doc("Studio Component")
	component.component_name = component_name
	component.block = frappe.as_json(block or {"componentName": "div", "children": []}, indent=None)
	for input_row in inputs or []:
		component.append("inputs", input_row)
	# only the files of an app can bring the input rows of an older component
	with patch.dict(frappe.flags, in_import=bool(inputs)):
		component.insert()
	return component


def component_ref(component) -> dict:
	return {"componentName": component.name, "isStudioComponent": True, "children": []}


def variants_block(block_id: str, set_name: str, options: list[tuple[str, str | None]]) -> dict:
	"""A Variants block, one child per (block id, option name). An unnamed option carries no name."""
	return {
		"componentId": block_id,
		"componentName": "Variants",
		"componentProps": {"name": set_name},
		"children": [
			{
				"componentId": option_id,
				"componentName": "container",
				"children": [],
				**({"variantOptionName": option_name} if option_name else {}),
			}
			for option_id, option_name in options
		],
	}


def make_page_with_data(app_name: str):
	page = make_studio_page(app_name, page_title="Board", route="/board", published=0)
	page.append("resources", TODO_RESOURCE)
	page.append("variables", {"variable_name": "count", "variable_type": "Number"})
	page.script = PAGE_SCRIPT
	page.tab_title = "{{ todos.data?.length }} todos"
	page.save()
	return page


class TestStudioPage(IntegrationTestCase):
	def test_keep_variant_collapses_the_block_to_the_chosen_option(self):
		app = make_studio_app(app_name="variants-" + frappe.generate_hash(length=8))
		hero = variants_block("Variants-hero", "Hero", [("option-a", "A"), ("option-b", "B")])
		blocks = [{"componentId": "root", "componentName": "div", "children": [hero]}]
		page = make_studio_page(app.name, blocks=frappe.as_json(blocks), route="/variants")

		ambiguous = frappe.parse_json(frappe.as_json(blocks))
		ambiguous[0]["children"][0]["children"][1]["variantOptionName"] = "A"
		frappe.db.set_value("Studio Page", page.name, "blocks", frappe.as_json(ambiguous))
		self.assertRaises(frappe.ValidationError, keep_variant, app.name, page.name, "Variants-hero", "A")
		frappe.db.set_value("Studio Page", page.name, "blocks", frappe.as_json(blocks))

		# the message names the option, so a bad option is not reported as a missing block
		with self.assertRaises(frappe.ValidationError) as refused:
			keep_variant(app.name, page.name, "Variants-hero", "C")
		self.assertIn('option "C"', str(refused.exception))

		# the draft holds the options the other way round, as a reorder leaves them
		draft = frappe.parse_json(frappe.as_json(blocks))
		draft[0]["children"][0]["children"].reverse()
		frappe.db.set_value("Studio Page", page.name, "draft_blocks", frappe.as_json(draft))

		keep_variant(app.name, page.name, "Variants-hero", "B")

		for field in ("draft_blocks", "blocks"):
			kept = frappe.parse_json(frappe.db.get_value("Studio Page", page.name, field))
			self.assertEqual(kept[0]["children"][0]["componentId"], "option-b")
			self.assertNotIn("variantOptionName", kept[0]["children"][0])
		self.assertRaises(frappe.ValidationError, keep_variant, app.name, page.name, "missing-block", "A")

	def test_keep_variant_resolves_into_a_studio_component(self):
		app = make_studio_app(app_name="variants-" + frappe.generate_hash(length=8))
		component = make_component(
			"Card " + frappe.generate_hash(length=8),
			block={
				"componentId": "comp-root",
				"componentName": "div",
				"children": [variants_block("Variants-card", "Card", [("card-a", "A"), ("card-b", "B")])],
			},
		)
		blocks = [
			{
				"componentId": "root",
				"componentName": "div",
				"children": [
					{
						"componentId": "card-1",
						"componentName": component.name,
						"isStudioComponent": True,
						"children": [],
					}
				],
			}
		]
		page = make_studio_page(app.name, blocks=frappe.as_json(blocks), route="/component-variants")

		self.assertIn("Card", page.get_unresolved_variants())

		keep_variant(app.name, page.name, "Variants-card", "B")

		kept = frappe.parse_json(frappe.db.get_value("Studio Component", component.name, "block"))
		self.assertEqual(kept["children"][0]["componentId"], "card-b")
		self.assertNotIn("variantOptionName", kept["children"][0])
		self.assertEqual(page.reload().get_unresolved_variants(), [])

	def test_publish_reports_unresolved_variants(self):
		app = make_studio_app(app_name="variants-" + frappe.generate_hash(length=8))
		# options without names of their own, so a Keep has to find them by position
		hero = variants_block("Variants-hero", "Hero", [("option-a", None), ("option-b", None)])
		blocks = [{"componentId": "root", "componentName": "div", "children": [hero]}]
		page = make_studio_page(app.name, blocks=frappe.as_json(blocks), route="/variant-drafts")
		self.assertEqual(page.publish()["unresolved_variants"], ["Hero"])

		keep_variant(app.name, page.name, "Variants-hero", "Option 1")
		page.reload()
		self.assertEqual(page.publish()["unresolved_variants"], [])

	def test_page_title_must_scrub_to_a_single_folder_name(self):
		app = make_studio_app(app_name="title-" + frappe.generate_hash(length=8))
		self.assertRaises(frappe.ValidationError, make_studio_page, app.name, page_title="../../outside")

		page = make_studio_page(app.name, page_title="What's next?", route="/whats-next")
		page.page_title = "nested/title"
		self.assertRaises(frappe.ValidationError, page.save)

		make_studio_page(app.name, page_title="Sales Order", route="/sales")
		with self.assertRaisesRegex(frappe.ValidationError, "both become"):
			make_studio_page(app.name, page_title="Sales-Order", route="/sales-order")
		other = make_studio_page(app.name, page_title="Other", route="/other")
		other.page_title = "Sales-Order"
		with self.assertRaisesRegex(frappe.ValidationError, "both become"):
			other.save()

	def test_remove_empty_values(self):
		test_dict = {
			"keep_this": "value",
			"keep_false": False,
			"keep_zero": 0,
			"remove_this_null": None,
			"remove_this_empty_list": [],
			"remove_this_empty_dict": {},
			"nested_config": {"empty_value": "", "empty_dict": {}},
			"blocks": [
				{
					"componentName": "Button",
					"remove_empty_string": "",
					"remove_empty_list": [],
					"remove_empty_dict": {},
					"componentProps": {"empty_value": "", "false_value": False},
					"componentSlots": {
						"default": {
							"slotName": "default",
							"slotContent": [{"componentName": "TextBlock", "remove_empty_string": ""}],
						},
						"label": {"slotName": "label", "slotContent": ""},
					},
					"children": [
						{"componentName": "TextBlock", "remove_empty_string": ""},
					],
				}
			],
		}
		remove_empty_values(test_dict)
		self.assertEqual(
			test_dict,
			{
				"keep_this": "value",
				"keep_false": False,
				"keep_zero": 0,
				"nested_config": {"empty_value": "", "empty_dict": {}},
				"blocks": [
					{
						"componentName": "Button",
						"componentProps": {"empty_value": "", "false_value": False},
						"componentSlots": {
							"default": {
								"slotName": "default",
								"slotContent": [{"componentName": "TextBlock"}],
							},
							"label": {"slotName": "label", "slotContent": ""},
						},
						"children": [{"componentName": "TextBlock"}],
					}
				],
			},
		)

	def test_icon_bindings_are_rewritten_and_script_calls_are_reported(self):
		from frappe.studio.doctype.studio_page.patches import migrate_get_icon_calls

		app = make_studio_app(app_name="get-icon-app", app_title="Get Icon App")
		page = make_studio_page(
			app.name,
			blocks='[{"componentProps": {"icon": "{{ getIcon(\'sprout\') }}", "onClick": "() => getIcon(\'plus\')"}}]',
			script="const icon = getIcon('check')",
		)

		with patch("click.echo") as report:
			migrate_get_icon_calls.execute()

		page.reload()
		self.assertEqual(page.script, "const icon = getIcon('check')")
		self.assertIn('"icon": "lucide-sprout"', page.blocks)
		self.assertIn("() => getIcon('plus')", page.blocks)
		self.assertIn("getIcon('check')", str(report.call_args_list))
		self.assertIn("getIcon('plus')", str(report.call_args_list))

	def test_block_parsing(self):
		app = make_studio_app(app_name="serialization-" + frappe.generate_hash(length=10))
		blocks = [{"componentName": "div", "children": [{"componentName": "span"}]}]
		page = frappe.get_doc(
			doctype="Studio Page", studio_app=app.name, blocks=blocks, draft_blocks=blocks
		).insert()
		page.reload()
		self.assertEqual(page.blocks, frappe.as_json(blocks, indent=None))
		self.assertEqual(frappe.parse_json(page.blocks), blocks)
		self.assertEqual(frappe.parse_json(page.draft_blocks), blocks)

	def test_duplicate_page(self):
		app = make_studio_app(app_name="dup-" + frappe.generate_hash(length=10))
		page = make_page_with_data(app.name)

		copy = duplicate_page(page.name, app.name)

		self.assertEqual(copy.page_title, "Board Copy")
		self.assertEqual(copy.tab_title, "{{ todos.data?.length }} todos")
		self.assertNotEqual(copy.route, page.route)
		self.assertFalse(copy.published)
		self.assertEqual([r.resource_name for r in copy.resources], ["todos"])
		self.assertEqual([v.variable_name for v in copy.variables], ["count"])
		self.assertEqual(copy.script, PAGE_SCRIPT)

		second_copy = duplicate_page(page.name, app.name)
		self.assertEqual(second_copy.page_title, "Board Copy 1")

	def test_paste_page(self):
		app = make_studio_app(app_name="paste-" + frappe.generate_hash(length=10))
		source = make_page_with_data(app.name)
		target = make_studio_page(app.name, page_title="Target", route="/target")
		component = make_component("Card")
		component.script = "export default {\n\tprops: { title: String },\n}\n"
		component.save()
		blocks = [{"componentName": "div", "children": [component_ref(component)]}]
		copy = source.get_copy(blocks)
		frappe.delete_doc("Studio Component", component.name)

		paste_page(app.name, {**copy, "blocks": blocks}, target_page=target.name)

		target.reload()
		self.assertEqual(target.page_title, "Target")
		self.assertEqual(target.route, "/target")
		self.assertEqual(frappe.parse_json(target.draft_blocks), blocks)
		self.assertEqual([r.resource_name for r in target.resources], ["todos"])
		self.assertEqual(target.script, PAGE_SCRIPT)
		pasted = frappe.get_doc("Studio Component", component.name)
		self.assertEqual(pasted.component_name, "Card")
		self.assertEqual(pasted.block, component.block)
		self.assertEqual(pasted.script, component.script)

	def test_paste_data_source(self):
		app = make_studio_app(app_name="resource-" + frappe.generate_hash(length=10))
		page = make_studio_page(app.name)

		paste_data_source(app.name, page.name, TODO_RESOURCE)

		page.reload()
		self.assertEqual([resource.resource_name for resource in page.resources], ["todos"])
		with self.assertRaisesRegex(frappe.ValidationError, "already exists"):
			paste_data_source(app.name, page.name, TODO_RESOURCE)

	def test_paste_reports_conflicting_component(self):
		app = make_studio_app(app_name="conflict-" + frappe.generate_hash(length=10))
		component = make_component("Card")
		page = make_studio_page(app.name)
		copy = page.get_dependencies([component_ref(component)])["components"][0]
		page.reload()
		original_modified = page.modified
		matching_result = create_missing_dependencies(app.name, [copy], page_name=page.name)
		page.reload()
		self.assertEqual(page.modified, original_modified)
		self.assertEqual(matching_result["conflicts"]["components"], [])
		copy["block"] = frappe.as_json({"componentName": "button", "children": []}, indent=None)

		result = create_missing_dependencies(app.name, [copy])

		component.reload()
		self.assertEqual(frappe.parse_json(component.block)["componentName"], "div")
		conflict = result["conflicts"]["components"][0]
		self.assertEqual(conflict["name"], "Card")
		self.assertEqual(frappe.parse_json(conflict["existing"]["block"])["componentName"], "div")
		self.assertEqual(frappe.parse_json(conflict["copied"]["block"])["componentName"], "button")

		create_missing_dependencies(app.name, [copy], overwrite_conflicts=True)
		component.reload()
		self.assertEqual(frappe.parse_json(component.block)["componentName"], "button")

	def test_paste_carries_file_dependencies(self):
		with exports_in_tempdir():
			source_app = make_studio_app(
				app_name="src-" + frappe.generate_hash(length=10), is_standard=1, frappe_app="frappe"
			)
			target_app = make_studio_app(
				app_name="dst-" + frappe.generate_hash(length=10), is_standard=1, frappe_app="frappe"
			)
			page = make_studio_page(source_app.name)
			page.get_app().write_files(
				[
					{"path": "components/Hero.vue", "content": "<template><h1 /></template>"},
					{"path": "stores/settings.js", "content": "export const x = 1"},
				]
			)
			page.script = 'import { x } from "@app/stores/settings"\nexport default function setup() {}'
			page.save()
			blocks = [{"componentName": "Hero", "isCustomVueComponent": True}]

			copy = page.get_copy(blocks)
			self.assertEqual(
				[file["path"] for file in copy["files"]], ["components/Hero.vue", "stores/settings.js"]
			)

			pasted = paste_page(target_app.name, {**copy, "blocks": blocks})

			self.assertEqual(
				frappe.read_file(os.path.join(pasted.get_app().get_folder_path(), "components/Hero.vue")),
				"<template><h1 /></template>",
			)
			self.assertEqual(
				frappe.read_file(os.path.join(pasted.get_app().get_folder_path(), "stores/settings.js")),
				"export const x = 1",
			)

	def test_database_page_copy_carries_transitive_file_dependencies(self):
		user = make_studio_user("studio-copy@example.com")
		with self.set_user(user):
			source = make_studio_app(app_name="copy-src-" + frappe.generate_hash(length=8))
			target = make_studio_app(app_name="copy-dst-" + frappe.generate_hash(length=8))
			page = make_studio_page(source.name, page_title="Board")
			source.write_files(
				[
					{
						"path": "stores/settings.js",
						"content": 'import data from "./data.json"; export default data',
					},
					{"path": "stores/data.json", "content": '{"value": 7}'},
				]
			)
			page.script = 'import data from "../../stores/settings"; export default () => ({ data })'
			page.save()
			copy = page.get_copy([])
			self.assertEqual(
				[file["path"] for file in copy["files"]],
				["stores/data.json", "stores/settings.js"],
			)
			pasted = paste_page(target.name, {**copy, "blocks": []})
			self.assertEqual(files.get_db_files(target.name), copy["files"])
			files.write_db_file(target.name, "stores/data.json", '{"value": 8}')
			copy["files"].insert(0, {"path": "new.js", "content": "export default 1"})
			with self.assertRaisesRegex(frappe.ValidationError, "different content"):
				paste_page(target.name, {**copy, "blocks": []}, target_page=pasted.name)
			self.assertEqual(files.read_db_file(target.name, "stores/data.json"), '{"value": 8}')
			self.assertIsNone(files.read_db_file(target.name, "new.js"))

	def test_paste_rejects_conflicting_files_before_writing(self):
		with exports_in_tempdir():
			app = make_studio_app(
				app_name="files-" + frappe.generate_hash(length=10), is_standard=1, frappe_app="frappe"
			)
			app.write_files([{"path": "stores/settings.js", "content": "export const x = 1"}])

			with self.assertRaisesRegex(frappe.ValidationError, "different content"):
				app.write_files(
					[
						{"path": "stores/new.js", "content": "export const y = 1"},
						{"path": "stores/settings.js", "content": "export const x = 2"},
					]
				)

			self.assertFalse(os.path.exists(os.path.join(app.get_folder_path(), "stores/new.js")))
			self.assertEqual(
				frappe.read_file(os.path.join(app.get_folder_path(), "stores/settings.js")),
				"export const x = 1",
			)

	def test_copy_rejects_ambiguous_custom_component(self):
		with exports_in_tempdir():
			app = make_studio_app(
				app_name="files-" + frappe.generate_hash(length=10), is_standard=1, frappe_app="frappe"
			)
			app.write_files(
				[
					{"path": "components/Hero.vue", "content": "<template><h1 /></template>"},
					{"path": "views/Hero.vue", "content": "<template><h2 /></template>"},
				]
			)

			with self.assertRaisesRegex(frappe.ValidationError, "ambiguous"):
				app.find_vue_component("Hero")

	def test_copy_does_not_follow_file_links_outside_the_app(self):
		with exports_in_tempdir():
			app = make_studio_app(
				app_name="files-" + frappe.generate_hash(length=10), is_standard=1, frappe_app="frappe"
			)
			outside = os.path.join(os.path.dirname(app.get_folder_path()), "secret.js")
			with open(outside, "w") as f:
				f.write("export const secret = true")
			os.makedirs(os.path.join(app.get_folder_path(), "stores"))
			os.symlink(outside, os.path.join(app.get_folder_path(), "stores/secret.js"))

			with self.assertRaises(frappe.PermissionError):
				app.collect_files('import "@app/stores/secret.js"', "", [])

	def test_pasted_blocks_bring_the_data_sources_and_variables_they_use(self):
		app = make_studio_app(app_name="deps-" + frappe.generate_hash(length=10))
		source = make_page_with_data(app.name)
		target = make_studio_page(app.name, page_title="Target", route="/target")
		blocks = [{"componentName": "div", "innerHTML": "{{ todos.data.length }} / {{ count }}"}]

		deps = source.get_dependencies(blocks)
		self.assertEqual([r["resource_name"] for r in deps["resources"]], ["todos"])
		self.assertEqual([v["variable_name"] for v in deps["variables"]], ["count"])

		first_result = create_missing_dependencies(
			app.name, page_name=target.name, resources=deps["resources"], variables=deps["variables"]
		)
		target.reload()
		first_modified = target.modified
		self.assertEqual(first_result["modified"], str(first_modified))
		equivalent_resources = [{**deps["resources"][0], "fields": ["name"]}]
		second_result = create_missing_dependencies(
			app.name, page_name=target.name, resources=equivalent_resources, variables=deps["variables"]
		)

		target.reload()
		self.assertEqual([r.resource_name for r in target.resources], ["todos"])
		self.assertEqual([v.variable_name for v in target.variables], ["count"])
		self.assertEqual(target.modified, first_modified)
		self.assertEqual(str(second_result["modified"]), str(first_modified))
		no_conflicts = {"components": [], "resources": [], "variables": []}
		self.assertEqual(second_result["conflicts"], no_conflicts)

	def test_pasted_blocks_report_conflicting_page_data(self):
		app = make_studio_app(app_name="deps-" + frappe.generate_hash(length=10))
		source = make_page_with_data(app.name)
		target = make_studio_page(app.name, page_title="Target", route="/target")
		target.append("resources", {**TODO_RESOURCE, "fields": '["description"]'})
		target.append(
			"variables", {"variable_name": "count", "variable_type": "String", "initial_value": "zero"}
		)
		target.save()
		dependencies = source.get_dependencies([{"innerHTML": "{{ todos.data }} {{ count }}"}])

		result = create_missing_dependencies(
			app.name,
			page_name=target.name,
			resources=dependencies["resources"],
			variables=dependencies["variables"],
		)

		target.reload()
		self.assertEqual(len(target.resources), 1)
		self.assertEqual(target.resources[0].fields, '["description"]')
		self.assertEqual(len(target.variables), 1)
		self.assertEqual(target.variables[0].variable_type, "String")
		resource_conflict = result["conflicts"]["resources"][0]
		variable_conflict = result["conflicts"]["variables"][0]
		self.assertEqual(resource_conflict["name"], "todos")
		self.assertEqual(resource_conflict["existing"]["fields"], '["description"]')
		self.assertEqual(resource_conflict["copied"]["fields"], '["name"]')
		self.assertEqual(variable_conflict["name"], "count")
		self.assertEqual(variable_conflict["existing"]["variable_type"], "String")
		self.assertEqual(variable_conflict["copied"]["variable_type"], "Number")

		create_missing_dependencies(
			app.name,
			page_name=target.name,
			resources=dependencies["resources"],
			overwrite_conflicts=True,
		)
		target.reload()
		self.assertEqual(target.resources[0].fields, '["name"]')
		self.assertEqual(target.variables[0].variable_type, "String")

		create_missing_dependencies(
			app.name,
			page_name=target.name,
			variables=dependencies["variables"],
			overwrite_conflicts=True,
		)
		target.reload()
		self.assertEqual(target.variables[0].variable_type, "Number")

	def test_unused_component_files_are_removed(self):
		with exports_in_tempdir():
			app = make_studio_app(
				app_name="cleanup-" + frappe.generate_hash(length=10), is_standard=1, frappe_app="frappe"
			)
			component = make_component("Card")
			page = make_studio_page(app.name, blocks=frappe.as_json([component_ref(component)]))
			other = make_studio_page(
				app.name,
				page_title="Other",
				route="/other",
				blocks=frappe.as_json([component_ref(component)]),
			)
			path = os.path.join(page.get_component_folder_path(), f"{frappe.scrub(component.name)}.json")
			self.assertTrue(os.path.exists(path))

			handwritten = os.path.join(page.get_component_folder_path(), "MyWidget.vue")
			with open(handwritten, "w") as f:
				f.write("<template><div /></template>")

			page.blocks = "[]"
			page.save()
			self.assertTrue(os.path.exists(path))  # still used by the other page
			self.assertTrue(os.path.exists(handwritten))  # a hand-written file is not a component file

			other.delete()
			self.assertFalse(os.path.exists(path))
			self.assertTrue(os.path.exists(handwritten))

	def test_standard_pages_cannot_be_changed_outside_developer_mode(self):
		app = make_studio_app(app_name="deployed-" + frappe.generate_hash(length=10))
		page = make_studio_page(app.name)
		app.db_set({"is_standard": 1, "frappe_app": "studio"})
		page.db_set("is_standard", 1)
		with patch.dict(frappe.conf, {"developer_mode": 0}):
			page.page_title = "Edited Page"
			self.assertRaises(frappe.PermissionError, page.save)
			self.assertRaises(frappe.PermissionError, make_studio_page, app.name, route="/new-page")
			self.assertRaises(frappe.PermissionError, frappe.delete_doc, "Studio Page", page.name)

	def test_paste_rejects_target_page_from_another_app(self):
		app = make_studio_app(app_name="target-" + frappe.generate_hash(length=10))
		other_app = make_studio_app(app_name="other-" + frappe.generate_hash(length=10))
		target = make_studio_page(other_app.name)

		with self.assertRaisesRegex(frappe.PermissionError, "does not belong"):
			paste_page(app.name, {"blocks": []}, target_page=target.name)

	def test_pages_keep_distinct_routes(self):
		app = make_studio_app(app_name="routes-" + frappe.generate_hash(length=10))
		make_studio_page(app.name, page_title="Home", route="/home", published=1)
		page = make_studio_page(app.name, page_title="About", route="/about", published=1)

		self.assertRaises(frappe.ValidationError, page.save_page_field, "route", "/home")
		page.reload()
		page.route = "/home"
		self.assertRaises(frappe.ValidationError, page.save)

		# preview routes unpublished pages too, so a draft cannot take the route either
		self.assertRaises(
			frappe.ValidationError,
			make_studio_page,
			app.name,
			page_title="Home Draft",
			route="/home",
			published=0,
		)

	def test_a_repository_page_script_exports_as_javascript_and_new_files_use_typescript(self):
		with exports_in_tempdir():
			app = make_studio_app(
				app_name="ts-" + frappe.generate_hash(length=10), is_standard=1, frappe_app="frappe"
			)
			page = make_studio_page(app.name, page_title="Board", script="console.log('one')")
			# The database script is JavaScript, so enabling export keeps the language.
			page.export_script_to_file()
			self.assertTrue(page.get_script_file_path().endswith("board.js"))

			# A page that has no script file yet gets TypeScript.
			os.remove(page.get_script_file_path())
			page.db_set("script", "console.log('two')", update_modified=False)
			page.reload()
			page.write_script_file()
			self.assertTrue(page.get_script_file_path().endswith("board.ts"))

			os.rename(page.get_script_file_path(), os.path.join(page.get_folder_path(), "board.js"))
			page.db_set("script", "console.log('three')", update_modified=False)
			page.reload()
			page.write_script_file()

			self.assertTrue(page.get_script_file_path().endswith("board.js"))
			self.assertEqual(frappe.read_file(page.get_script_file_path()), "console.log('three')")
			self.assertFalse(os.path.exists(os.path.join(page.get_folder_path(), "board.ts")))

	def test_retitle_with_the_same_stem_keeps_the_export(self):
		with exports_in_tempdir():
			app = make_studio_app(
				app_name="retitle-" + frappe.generate_hash(length=10), is_standard=1, frappe_app="frappe"
			)
			page = make_studio_page(app.name, page_title="My Page", script="console.log('kept')")
			page.export_script_to_file()

			page.page_title = "My page"
			page.save()

			self.assertTrue(os.path.exists(page.get_folder_path(with_filename=True)))
			self.assertEqual(frappe.read_file(page.get_script_file_path()), "console.log('kept')")

	def test_standard_page_script_is_copied_as_file(self):
		with exports_in_tempdir():
			app = make_studio_app(app_name="dup-" + frappe.generate_hash(length=10))
			page = make_page_with_data(app.name)
			app.reload()
			app.enable_app_export("frappe")
			page.reload()
			self.assertFalse(page.script)

			copy = duplicate_page(page.name, app.name)

			self.assertTrue(copy.is_standard)
			self.assertFalse(copy.script)
			self.assertEqual(frappe.read_file(copy.get_script_file_path()), PAGE_SCRIPT)


class TestGuestRendering(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.addClassCleanup(cls.delete_committed_fixtures)
		cls.app = make_studio_app(app_title="Guest Test App", app_name="guest-test-app")
		cls.nested_card = make_component("Nested Card")
		cls.hero = make_component(
			"Hero Section",
			block={"componentName": "div", "children": [component_ref(cls.nested_card)]},
			inputs=[{"input_name": "title", "type": "String"}],
		)
		cls.secret_widget = make_component("Secret Widget")
		cls.public_page = make_studio_page(
			cls.app.name,
			page_title="Public Page",
			route="/public",
			tab_title="{{ count > 1 ? 'Items' : 'Item' }}",
			allow_guest=1,
			blocks=frappe.as_json([{"componentName": "div", "children": [component_ref(cls.hero)]}]),
		)
		cls.private_page = make_studio_page(
			cls.app.name,
			page_title="Private Page",
			route="/private",
			blocks=frappe.as_json([component_ref(cls.secret_widget)]),
		)
		cls.draft_page = make_studio_page(
			cls.app.name, page_title="Draft Page", route="/draft", published=0, allow_guest=1
		)
		cls.members_app = make_studio_app(app_title="Members App", app_name="members-app")
		cls.members_page = make_studio_page(cls.members_app.name, page_title="Members Home", route="/home")

	@classmethod
	def delete_committed_fixtures(cls):
		"""Remove the fixtures `get_context` committed, which the class rollback cannot undo."""
		delete_docs_if_committed("Studio App", "guest-test-app", "members-app")
		component_names = ["Hero Section", "Nested Card", "Secret Widget"]
		components = frappe.get_all(
			"Studio Component", filters={"component_name": ["in", component_names]}, pluck="name"
		)
		delete_docs_if_committed("Studio Component", *components)

	def as_guest(self):
		frappe.set_user("Guest")
		self.addCleanup(frappe.set_user, "Administrator")

	def test_guest_gets_public_page(self):
		self.as_guest()
		page = get_page(self.app.name, self.public_page.name)
		self.assertEqual(page["name"], self.public_page.name)
		self.assertEqual(page["tab_title"], "{{ count > 1 ? 'Items' : 'Item' }}")

	def test_guest_gets_404_for_anything_not_public(self):
		self.as_guest()
		for page_name in (self.private_page.name, self.draft_page.name, "page-nonexistent"):
			frappe.local.message_log = []
			with self.assertRaises(frappe.DoesNotExistError):
				get_page(self.app.name, page_name)
			# one reply for every case, so a guest can't tell a private page from a missing one
			self.assertEqual(
				[frappe.parse_json(m)["message"] for m in frappe.local.message_log], ["Page not found"]
			)

	def test_page_of_another_app_is_not_found(self):
		with self.assertRaises(frappe.DoesNotExistError):
			get_page(self.app.name, self.members_page.name)

	def test_guest_cannot_preview_public_pages(self):
		self.as_guest()
		with self.assertRaisesRegex(
			frappe.PermissionError, "You do not have permission to preview this page"
		):
			get_page(self.app.name, self.public_page.name, preview=True)

	def test_logged_in_user_gets_private_page(self):
		page = get_page(self.app.name, self.private_page.name)
		self.assertEqual(page["name"], self.private_page.name)

	def test_renderer_serves_guests_only_apps_with_public_pages(self):
		self.as_guest()
		renderer = StudioAppRenderer(path=f"{self.app.route}/public")
		self.assertTrue(renderer.can_render())
		self.assertTrue(renderer.can_render_for_guest())

		members_renderer = StudioAppRenderer(path=f"{self.members_app.route}/home")
		self.assertTrue(members_renderer.can_render())
		self.assertFalse(members_renderer.can_render_for_guest())
		with self.assertRaises(frappe.Redirect):
			members_renderer.render()

	def test_renderer_never_serves_previews_to_guests(self):
		self.as_guest()
		renderer = StudioAppRenderer(path=f"dev/{self.app.route}/public")
		self.assertTrue(renderer.can_render())
		self.assertFalse(renderer.can_render_for_guest())
		with self.assertRaises(frappe.Redirect):
			renderer.render()

	def test_app_pages_filtered_for_guest(self):
		self.as_guest()
		context = frappe._dict()
		self.app.get_context(context)
		self.assertTrue(context.is_guest)
		self.assertEqual([page.route for page in context.app_pages], ["/public"])

	def test_app_pages_unfiltered_for_logged_in_user(self):
		context = frappe._dict()
		self.app.get_context(context)
		self.assertFalse(context.is_guest)
		self.assertEqual({page.route for page in context.app_pages}, {"/public", "/private"})

	def test_page_ships_its_component_definitions(self):
		self.as_guest()
		page = get_page(self.app.name, self.public_page.name)
		components = {component["name"]: component for component in page["components"]}
		self.assertEqual(set(components), {self.hero.name, self.nested_card.name})
		self.assertEqual(components[self.hero.name]["inputs"][0]["input_name"], "title")
		self.assertEqual(components[self.nested_card.name]["inputs"], [])

	def test_get_page_is_guest_whitelisted(self):
		self.as_guest()
		frappe.is_whitelisted(get_page)
