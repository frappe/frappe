# Copyright (c) 2026, Frappe Technologies and Contributors
# License: MIT. See LICENSE

import json

import frappe
from frappe.desk.doctype.custom_sidebar.custom_sidebar import (
	add_user_sidebar_item,
	get_customization,
	get_site_sidebar_layer,
	get_user_sidebar_layer,
	save_sidebar_customization,
	save_site_sidebar,
)
from frappe.desk.doctype.custom_sidebar.test_custom_sidebar import MODULE, CustomizationTestCase

TODO = {"added": 1, "type": "Link", "link_type": "DocType", "link_to": "ToDo", "label": "My ToDos"}
NOTE = {"added": 1, "type": "Link", "link_type": "DocType", "link_to": "Note", "label": "Notes"}


def section(label: str) -> dict:
	return {"added": 1, "type": "Section Break", "label": label, "collapsible": 1}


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
		self.layer = self.seed_layer(
			self.user, [section("Follow-ups"), TODO, section("Follow-ups"), {**TODO, "label": "Again"}, NOTE]
		)

	def seed_layer(self, user: str | None, rows: list[dict]):
		"""Store `rows` as they were stored before this check, past `validate`."""
		doc = frappe.get_doc({"doctype": "Custom Sidebar", "module": MODULE, "user": user or ""})
		doc.insert(ignore_permissions=True)
		for row in rows:
			doc.append("sidebar_items", row).db_insert()

		frappe.clear_cache()
		return frappe.get_doc("Custom Sidebar", doc.name)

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
