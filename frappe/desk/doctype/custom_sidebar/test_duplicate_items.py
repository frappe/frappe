# Copyright (c) 2026, Frappe Technologies and Contributors
# License: MIT. See LICENSE

import json

import frappe
from frappe.desk.doctype.custom_sidebar.custom_sidebar import (
	add_site_sidebar_item,
	add_user_sidebar_item,
	get_customization,
	get_site_sidebar_layer,
	get_user_sidebar_layer,
	save_sidebar_customization,
	save_site_sidebar,
)
from frappe.desk.doctype.custom_sidebar.test_custom_sidebar import MODULE, CustomizationTestCase
from frappe.desk.doctype.custom_sidebar.test_sidebar_layers import MODULE as LAYERS_MODULE
from frappe.desk.doctype.custom_sidebar.test_sidebar_layers import USER as LAYERS_USER
from frappe.desk.doctype.custom_sidebar.test_sidebar_layers import SidebarLayersTestCase, row
from frappe.desk.doctype.sidebar.test_sidebar import system_write

TODO = {"added": 1, "type": "Link", "link_type": "DocType", "link_to": "ToDo", "label": "My ToDos"}
NOTE = {"added": 1, "type": "Link", "link_type": "DocType", "link_to": "Note", "label": "Notes"}


def section(label: str) -> dict:
	return {"added": 1, "type": "Section Break", "label": label, "collapsible": 1}


def seed_layer(rows: list[dict], **fields):
	"""Store a layer holding `rows` as one stored before this check would hold them, past `validate`."""
	doc = frappe.get_doc({"doctype": "Custom Sidebar", **fields})
	doc.insert(ignore_permissions=True)
	for item in rows:
		doc.append("sidebar_items", item).db_insert()

	frappe.clear_cache(doctype="Sidebar")
	return frappe.get_doc("Custom Sidebar", doc.name)


class TestASaveRefusesTwoRowsForOneItem(CustomizationTestCase):
	"""The merge keeps one row per identity and drops the rest without a word, so a save holding
	two rows for one item would lose one of them. It is refused instead, naming the item."""

	def save(self, layer: str, rows: list[dict]):
		if layer == "site":
			return save_site_sidebar(MODULE, json.dumps(rows))

		self.as_user()
		return save_sidebar_customization(MODULE, json.dumps(rows))

	def assertRefused(self, layer: str, rows: list[dict], label: str):
		with self.assertRaises(frappe.ValidationError) as refused:
			self.save(layer, rows)

		self.assertNotIsInstance(refused.exception, frappe.TimestampMismatchError)
		self.assertIn(label, str(refused.exception))

	def test_the_same_doctype_added_twice(self):
		for layer in ("site", "user"):
			with self.subTest(layer=layer):
				self.assertRefused(layer, [TODO, {**TODO, "label": "ToDo again"}], "My ToDos")
				frappe.set_user("Administrator")
				self.assertIsNone(get_customization(MODULE, None if layer == "site" else self.user))

	def test_two_added_sections_with_one_label(self):
		for layer in ("site", "user"):
			with self.subTest(layer=layer):
				self.assertRefused(
					layer, [section("Follow-ups"), TODO, section("Follow-ups"), NOTE], "Follow-ups"
				)

	def test_an_added_section_named_like_one_below(self):
		"""What the desk editor sends when someone adds a section with a label the sidebar already
		has: the existing section as a reference, and the new one as an added row."""
		save_site_sidebar(MODULE, json.dumps([section("Follow-ups"), TODO]))

		self.as_user()
		shown = get_user_sidebar_layer(MODULE)
		self.assertRefused("user", [*shown, section("Follow-ups"), NOTE], "Follow-ups")

	def test_an_added_doctype_the_sidebar_already_shows(self):
		save_site_sidebar(MODULE, json.dumps([TODO]))

		self.as_user()
		shown = get_user_sidebar_layer(MODULE)
		self.assertRefused("user", [*shown, {**TODO, "label": "Mine"}], "My ToDos")

	def test_one_item_sent_twice(self):
		frappe.set_user("Administrator")
		first = get_site_sidebar_layer(MODULE)[0]
		self.assertRefused("site", [first, {**first, "hidden": 1}], first["label"])

	def test_the_form_refuses_them_too(self):
		"""Every write reaches `validate`, not only the editor's endpoints."""
		self.as_user()
		doc = frappe.get_doc(
			{"doctype": "Custom Sidebar", "module": MODULE, "user": self.user, "sidebar_items": [TODO, TODO]}
		)
		with self.assertRaises(frappe.ValidationError) as refused:
			doc.insert()

		self.assertIn("My ToDos", str(refused.exception))

	def test_the_message_escapes_the_label(self):
		label = "<img src=x onerror=alert(1)>"
		self.assertRefused("site", [{**TODO, "label": label}, TODO], "&lt;img")

	def test_distinct_items_still_save(self):
		self.save("user", [section("Follow-ups"), TODO, section("Later"), NOTE])

		labels = [item["label"] for item in self.items()]
		self.assertEqual(labels.count("Follow-ups"), 1)
		self.assertIn("Later", labels)


class TestALayerStoredWithTwoRowsForOneItem(CustomizationTestCase):
	"""A layer stored before saves refused this keeps resolving as it did, and a save that sends
	nothing new about that item still goes through."""

	def setUp(self):
		super().setUp()
		self.layer = seed_layer(
			[section("Follow-ups"), TODO, section("Follow-ups"), {**TODO, "label": "Again"}, NOTE],
			module=MODULE,
			user=self.user,
		)

	def test_it_resolves_as_before(self):
		"""The first row of each identity wins, as the merge has always had it."""
		self.as_user()
		labels = [item["label"] for item in self.items()]

		self.assertEqual(labels.count("Follow-ups"), 1)
		self.assertIn("My ToDos", labels)
		self.assertNotIn("Again", labels)
		self.assertIn("Notes", labels)

	def test_saving_it_unchanged_from_the_editor(self):
		self.as_user()
		before = self.items()

		save_sidebar_customization(MODULE, json.dumps(get_user_sidebar_layer(MODULE)))

		self.assertEqual(self.items(), before)

	def test_saving_it_from_the_form(self):
		self.as_user()
		self.layer.label = "Mine"
		self.layer.save()

		self.assertEqual(len(self.layer.sidebar_items), 5)

	def test_adding_an_item_to_it(self):
		add_user_sidebar_item(
			MODULE, self.user, {"type": "Link", "link_type": "DocType", "link_to": "Event", "label": "Events"}
		)

		self.as_user()
		self.assertIn("Events", [item["label"] for item in self.items()])

	def test_a_form_save_cannot_add_a_third(self):
		self.as_user()
		self.layer.append("sidebar_items", {**TODO, "label": "Third"})

		with self.assertRaises(frappe.ValidationError):
			self.layer.save()

	def test_the_site_layer_too(self):
		site = seed_layer([TODO, {**TODO, "label": "Again"}], module=MODULE, user="")
		add_site_sidebar_item(
			MODULE, {"type": "Link", "link_type": "DocType", "link_to": "Event", "label": "Events"}
		)
		save_site_sidebar(MODULE, label="Site Says")

		self.assertEqual(frappe.db.get_value("Custom Sidebar", site.name, "label"), "Site Says")


class TestWhatASaveReplaces(SidebarLayersTestCase):
	"""What a save is compared with, where that is not simply the stored layer."""

	def ship_rows(self, rows: list[dict]) -> None:
		doc = frappe.get_doc("Sidebar", self.ship(LAYERS_MODULE, []))
		doc.set("items", rows)
		with system_write():
			doc.save(ignore_permissions=True)
		frappe.clear_cache(doctype="Sidebar")

	def test_a_sidebars_first_layer_copied_from_its_modules(self):
		"""While a module has two sidebars, a first save to one copies the module's layer. The copy
		holds what that layer held, so it is not refused for it."""
		self.ship(LAYERS_MODULE, ["ToDo"])
		second = self.ship("Test Sidebar Layers Two", ["Event"])
		self.addCleanup(frappe.delete_doc, "Sidebar", second, force=True, ignore_missing=True)
		seed_layer([TODO, {**TODO, "label": "Again"}], module=LAYERS_MODULE, user=LAYERS_USER)

		frappe.set_user(LAYERS_USER)
		save_sidebar_customization(sidebar=second, label="Mine")

		self.assertEqual(frappe.db.get_value("Custom Sidebar", {"sidebar": second}, "label"), "Mine")

	def test_a_key_its_app_has_since_dropped(self):
		"""A reference by fixed key and an added row for the same DocType were two items. Once the
		app drops the key they are one, on both sides of the comparison."""
		self.ship_rows([row("ToDo", key="todo"), row("Note")])
		layer = seed_layer(
			[{**row("ToDo"), "key": "todo", "label": "Mine"}, {**TODO, "label": "Mine too"}],
			sidebar=LAYERS_MODULE,
			user=LAYERS_USER,
		)
		self.ship(LAYERS_MODULE, ["ToDo", "Note"])

		frappe.set_user(LAYERS_USER)
		layer.reload()
		layer.label = "Relabelled"
		layer.save()
