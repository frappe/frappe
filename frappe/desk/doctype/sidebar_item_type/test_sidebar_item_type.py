# Copyright (c) 2026, Frappe Technologies and Contributors
# License: MIT. See LICENSE

"""Sidebar items as item types: old rows read the same, apps ship types, fixed keys hold."""

import json

import frappe
from frappe.desk.doctype.custom_sidebar.custom_sidebar import (
	get_customization,
	get_sidebar_layer,
	save_sidebar_customization,
	save_site_sidebar,
)
from frappe.desk.doctype.custom_sidebar.test_custom_sidebar import make_user
from frappe.desk.doctype.custom_sidebar.test_sidebar_layers import USER, SidebarLayersTestCase, row
from frappe.desk.doctype.sidebar.sidebar import (
	get_sidebar_bases,
	get_sidebar_items,
	item_key,
	resolve_sidebar,
)
from frappe.desk.doctype.sidebar.test_sidebar import no_developer_mode, sidebarless_module, system_write
from frappe.desk.doctype.sidebar_item.sidebar_item import payload_columns, set_item_type
from frappe.desk.doctype.sidebar_item_type.sidebar_item_type import (
	ITEM_TYPES_CACHE_KEY,
	offered_item_types,
)
from frappe.modules.import_file import import_doc

MODULE = "Test Sidebar Layers"
REPORT = "Permitted Documents For User"
FRAPPE_TYPES = ["Dashboard", "DocType", "Page", "Report", "Section", "Spacer", "URL", "View", "Workspace"]


def section(label: str, **extra) -> dict:
	return {"type": "Section Break", "link_type": "DocType", "label": label, **extra}


class ItemTypeTestCase(SidebarLayersTestCase):
	def ship_rows(self, title: str, rows: list[dict], **fields) -> str:
		doc = (
			frappe.get_doc("Sidebar", title)
			if frappe.db.exists("Sidebar", title)
			else frappe.new_doc("Sidebar")
		)
		doc.update({"title": title, "module": MODULE, "app": "frappe", **fields})
		doc.set("items", rows)
		with system_write():
			doc.save(ignore_permissions=True)
		frappe.clear_cache(doctype="Sidebar")
		return doc.name

	def make_type(self, name: str, module: str, rule: str = "Always Visible", addable: int = 1) -> None:
		self.addCleanup(frappe.cache.delete_value, ITEM_TYPES_CACHE_KEY)
		self.addCleanup(frappe.delete_doc, "Sidebar Item Type", name, force=True, ignore_missing=True)
		with no_developer_mode(), system_write():
			frappe.get_doc(
				{
					"doctype": "Sidebar Item Type",
					"type_name": name,
					"module": module,
					"permission_rule": rule,
					"addable": addable,
				}
			).insert(ignore_permissions=True)


class TestOldRowsReadTheSame(ItemTypeTestCase):
	def test_frappe_ships_the_desk_types_and_view(self):
		self.assertEqual(sorted(frappe.get_all("Sidebar Item Type", pluck="name")), FRAPPE_TYPES)

	def test_old_json_still_imports(self):
		import_doc(
			{
				"doctype": "Sidebar",
				"name": MODULE,
				"title": MODULE,
				"module": MODULE,
				"app": "frappe",
				"items": [
					section("Main", key="stale-key-from-older-code"),
					row("ToDo", child=1, key="stale"),
					{"type": "Link", "link_type": "URL", "url": "https://frappe.io", "label": "Docs"},
					{"type": "Link", "link_type": "Report", "link_to": "ToDo", "label": "Report"},
				],
			}
		)
		stored = frappe.get_doc("Sidebar", MODULE).items
		self.assertEqual(
			[(r.item_type, r.link_doctype, r.key) for r in stored],
			[
				("Section", "DocType", None),
				("DocType", "DocType", None),
				("URL", None, None),
				("Report", "Report", None),
			],
		)

	def test_identities_are_what_they_were(self):
		"""The identity of a converted row is the string the old columns gave, so every stored
		customization and anchor still names its item."""
		self.ship_rows(MODULE, [section("Main"), row("ToDo", child=1)])
		rows = get_sidebar_items([MODULE])[MODULE]
		self.assertEqual(
			[(r.type, r.link_type, item_key(r)) for r in rows],
			[
				("Section Break", "DocType", item_key(section("Main"))),
				("Link", "DocType", "Link|DocType|ToDo||"),
			],
		)

	def test_a_row_the_patch_has_not_reached_reads_as_it_did(self):
		"""A migrate that stops before the patch leaves rows with no item type; boot reads them by
		the old columns, so nobody's sidebar changes in between."""
		self.ship_rows(MODULE, [section("Main"), row("ToDo", child=1)])
		before = [(r.type, r.link_type, item_key(r)) for r in get_sidebar_items([MODULE])[MODULE]]
		item = frappe.qb.DocType("Sidebar Item")
		frappe.qb.update(item).set(item.item_type, None).set(item.link_doctype, None).where(
			item.parent == MODULE
		).run()
		after = [(r.type, r.link_type, item_key(r)) for r in get_sidebar_items([MODULE])[MODULE]]
		self.assertEqual(after, before)

	def test_a_list_and_a_view_of_one_doctype_are_two_items(self):
		as_list = {"item_type": "DocType", "link_doctype": "DocType", "link_to": "ToDo"}
		as_view = {"item_type": "View", "link_doctype": "List View Settings", "link_to": "ToDo"}
		self.assertNotEqual(item_key(as_list), item_key(as_view))
		self.assertEqual(item_key(as_view), "View|List View Settings|ToDo||")

	def test_a_row_naming_its_type_keeps_it(self):
		stored = {"item_type": "Section", "type": "Link", "link_type": "DocType"}
		set_item_type(stored)
		self.assertEqual(stored["item_type"], "Section")

	def test_editing_the_old_columns_of_a_stored_row_still_changes_it(self):
		"""Code that still writes `type` / `link_type` on a stored row, a shipped one or a layer's."""
		self.ship_rows(MODULE, [row("ToDo"), row("Note")])
		shipped = frappe.get_doc("Sidebar", MODULE)
		shipped.items[1].update({"link_type": "Report", "link_to": REPORT})
		with system_write():
			shipped.save(ignore_permissions=True)
		stored = frappe.get_doc("Sidebar", MODULE).items[1]
		self.assertEqual(
			(stored.item_type, stored.link_doctype, stored.link_to), ("Report", "Report", REPORT)
		)

		layer = frappe.new_doc("Custom Sidebar").update({"sidebar": MODULE, "user": self.user})
		layer.append(
			"sidebar_items", {"item_type": "DocType", "link_to": "ToDo", "label": "Mine", "added": 1}
		)
		layer.insert(ignore_permissions=True)
		layer.sidebar_items[0].update({"link_type": "Report", "link_to": REPORT})
		layer.save(ignore_permissions=True)
		stored = frappe.get_doc("Custom Sidebar", layer.name).sidebar_items[0]
		self.assertEqual(
			(stored.item_type, stored.link_doctype, stored.link_to), ("Report", "Report", REPORT)
		)

	def test_changing_a_rows_kind_drops_the_old_kinds_doctype(self):
		self.ship_rows(
			MODULE,
			[
				row("ToDo"),
				{"item_type": "View", "link_doctype": "Role", "link_to": "Guest", "label": "Roles"},
			],
		)
		shipped = frappe.get_doc("Sidebar", MODULE)
		shipped.items[0].update({"item_type": "Report", "link_to": REPORT})
		shipped.items[1].update({"item_type": "Section", "link_to": None, "label": "Main"})
		with system_write():
			shipped.save(ignore_permissions=True)

		stored = frappe.get_doc("Sidebar", MODULE).items
		self.assertEqual(
			[(r.item_type, r.link_doctype, r.type, r.link_type) for r in stored],
			[("Report", "Report", "Link", "Report"), ("Section", None, "Section Break", None)],
		)

	def test_a_stored_row_keeps_the_old_columns_filled(self):
		"""Code that reads `type` / `link_type` off a stored row keeps working."""
		self.ship_rows(
			MODULE,
			[
				{"item_type": "Section", "label": "Main"},
				{"item_type": "DocType", "link_to": "ToDo", "label": "ToDo", "child": 1},
				{"item_type": "URL", "url": "https://frappe.io", "label": "Docs"},
				{"item_type": "Report", "link_to": REPORT, "label": "Perms"},
				{"item_type": "View", "link_doctype": "Role", "link_to": "Guest", "label": "Roles"},
				{"item_type": "Spacer"},
			],
		)
		stored = frappe.get_doc("Sidebar", MODULE).items
		self.assertEqual(
			[(r.type, r.link_type) for r in stored],
			[
				("Section Break", None),
				("Link", "DocType"),
				("Link", "URL"),
				("Link", "Report"),
				("Link", None),
				("Spacer", None),
			],
		)

	def test_a_layer_row_and_an_import_keep_them_filled_too(self):
		self.ship_rows(MODULE, [row("ToDo")])
		frappe.set_user(USER)
		added = {"added": 1, "item_type": "Section", "label": "Mine"}
		save_sidebar_customization(sidebar=MODULE, items=json.dumps([*self.read()["items"], added]))
		layer = get_customization(MODULE, self.user)
		self.assertEqual([(r.type, r.link_type) for r in layer.sidebar_items], [("Section Break", None)])

		frappe.set_user("Administrator")
		import_doc(
			{
				"doctype": "Sidebar",
				"name": MODULE,
				"title": MODULE,
				"module": MODULE,
				"items": [{"item_type": "Workspace", "link_to": "Website", "label": "Website"}],
			}
		)
		stored = frappe.get_doc("Sidebar", MODULE).items
		self.assertEqual(
			[(r.type, r.link_type, r.link_doctype) for r in stored], [("Link", "Workspace", "Workspace")]
		)


class TestFixedKeys(ItemTypeTestCase):
	def test_an_app_renaming_a_keyed_section_keeps_what_the_site_changed(self):
		self.ship_rows(MODULE, [{**section("Follow-ups"), "key": "follow_ups"}, row("ToDo", child=1)])
		frappe.set_user(USER)
		items = self.read()["items"]
		items[0]["keep_closed"] = 1
		save_sidebar_customization(sidebar=MODULE, items=json.dumps(items))

		frappe.set_user("Administrator")
		self.ship_rows(MODULE, [{**section("Follow ups & Tasks"), "key": "follow_ups"}, row("ToDo", child=1)])
		frappe.set_user(USER)
		shown = resolve_sidebar(MODULE, self.user).items[0]
		self.assertEqual(
			(shown["key"], shown["label"], shown["keep_closed"]), ("follow_ups", "Follow ups & Tasks", 1)
		)

	def test_a_keyed_link_is_found_by_its_key_when_its_link_changes(self):
		self.ship_rows(MODULE, [row("ToDo", key="tasks"), row("Note")])
		frappe.set_user(USER)
		items = self.read()["items"]
		items[0]["label"] = "My tasks"
		save_sidebar_customization(sidebar=MODULE, items=json.dumps(items))
		self.assertEqual(get_customization(MODULE, self.user).sidebar_items[0].key, "tasks")

		frappe.set_user("Administrator")
		self.ship_rows(MODULE, [row("Event", key="tasks"), row("Note")])
		frappe.set_user(USER)
		shown = resolve_sidebar(MODULE, self.user).items[0]
		self.assertEqual((shown["link_to"], shown["label"]), ("Event", "My tasks"))

	def test_an_app_keying_a_row_it_already_ships_keeps_what_was_changed(self):
		"""A layer saved before the key names the section by its label's hash and anchors to it."""
		self.ship_rows(MODULE, [row("ToDo"), section("Follow-ups"), row("Note", child=1)])
		frappe.set_user(USER)
		items = self.read()["items"]
		items[1]["keep_closed"] = 1
		save_sidebar_customization(sidebar=MODULE, items=json.dumps([items[1], items[2], items[0]]))

		frappe.set_user("Administrator")
		self.ship_rows(
			MODULE, [row("ToDo"), {**section("Follow-ups"), "key": "follow_ups"}, row("Note", child=1)]
		)
		frappe.set_user(USER)
		shown = resolve_sidebar(MODULE, self.user).items
		self.assertEqual(
			[i["key"] for i in shown], ["follow_ups", "Link|DocType|Note||", "Link|DocType|ToDo||"]
		)
		self.assertEqual(shown[0]["keep_closed"], 1)

	def test_a_layer_row_keeps_only_a_key_its_sidebar_ships(self):
		"""Any other key on a linked reference would name nothing, and the row would stop applying."""
		self.ship_rows(MODULE, [row("ToDo"), row("Note", key="notes")])
		layer = frappe.new_doc("Custom Sidebar").update({"sidebar": MODULE, "user": self.user})
		layer.append("sidebar_items", {**row("ToDo"), "key": "abc-1", "hidden": 1})
		layer.append("sidebar_items", {**row("Note"), "key": "notes", "label": "My notes"})
		layer.insert(ignore_permissions=True)

		self.assertEqual([r.key for r in layer.sidebar_items], [None, "notes"])
		frappe.set_user(USER)
		self.assertEqual([i["label"] for i in resolve_sidebar(MODULE, self.user).items], ["My notes"])

	def test_a_key_is_unique_and_holds_no_bar(self):
		for keys in (["a", "a"], ["a|b", None]):
			with self.subTest(keys=keys), self.assertRaises(frappe.ValidationError):
				self.ship_rows(MODULE, [row("ToDo", key=keys[0]), row("Note", key=keys[1])])

	def test_an_added_section_cannot_take_a_shipped_key(self):
		self.ship_rows(MODULE, [row("ToDo"), {**section("Follow-ups"), "key": "follow_ups"}])
		frappe.set_user(USER)
		added = {**section("Mine"), "added": 1, "key": "follow_ups"}
		layer = frappe.new_doc("Custom Sidebar").update({"sidebar": MODULE, "user": self.user})
		layer.append("sidebar_items", added)
		layer.insert(ignore_permissions=True)
		self.assertEqual([r.key for r in layer.sidebar_items], [None])

	def test_an_added_row_cannot_take_a_shipped_items_key(self):
		self.ship_rows(MODULE, [row("ToDo", key="tasks"), row("Note")])
		frappe.set_user(USER)
		items = [*self.read()["items"], row("Event", key="tasks", added=1)]
		save_sidebar_customization(sidebar=MODULE, items=json.dumps(items))
		self.assertEqual(
			[(r.link_to, r.key) for r in get_customization(MODULE, self.user).sidebar_items if r.added],
			[("Event", None)],
		)


class TestWhichTypesASidebarOffers(ItemTypeTestCase):
	def setUp(self):
		super().setUp()
		self.other_app_module = self.enterContext(
			sidebarless_module("Test Item Type App", app="test_item_type_app")
		)
		self.make_type("Test App Page", self.other_app_module)

	def test_a_desk_sidebar_offers_frappes_types_only(self):
		self.ship_rows(MODULE, [row("ToDo")])
		self.assertEqual(sorted(offered_item_types(MODULE)), FRAPPE_TYPES)
		self.assertEqual(sorted(self.read()["item_types"]), FRAPPE_TYPES)

	def test_an_apps_sidebar_offers_its_own_types_too(self):
		self.ship_rows(MODULE, [row("ToDo")], app="test_item_type_app")
		self.assertIn("Test App Page", offered_item_types(MODULE))

	def test_allowed_item_types_narrows_it(self):
		allowed = [{"item_type": "DocType"}, {"item_type": "Section"}, {"item_type": "Test App Page"}]
		self.ship_rows(MODULE, [row("ToDo")], app="test_item_type_app", allowed_item_types=allowed)
		self.assertEqual(sorted(offered_item_types(MODULE)), ["DocType", "Section", "Test App Page"])

	def test_a_save_refuses_a_type_the_sidebar_does_not_offer(self):
		self.ship_rows(MODULE, [row("ToDo")], allowed_item_types=[{"item_type": "DocType"}])
		frappe.set_user(USER)
		items = [*self.read()["items"], {**section("Mine"), "added": 1}]
		with self.assertRaises(frappe.ValidationError):
			save_sidebar_customization(sidebar=MODULE, items=json.dumps(items))

	def test_a_row_added_before_the_sidebar_narrowed_still_saves(self):
		self.ship_rows(MODULE, [row("ToDo")])
		frappe.set_user(USER)
		save_sidebar_customization(
			sidebar=MODULE, items=json.dumps([*self.read()["items"], {**section("Mine"), "added": 1}])
		)

		frappe.set_user("Administrator")
		self.ship_rows(MODULE, [row("ToDo")], allowed_item_types=[{"item_type": "DocType"}])
		frappe.set_user(USER)
		items = self.read()["items"]
		items[0]["label"] = "Tasks"
		save_sidebar_customization(sidebar=MODULE, items=json.dumps(items))
		self.assertEqual([i["label"] for i in resolve_sidebar(MODULE, self.user).items], ["Tasks", "Mine"])

	def test_a_new_page_skips_a_sidebar_that_takes_no_workspaces(self):
		from frappe.desk.doctype.custom_sidebar.custom_sidebar import add_site_sidebar_item

		self.ship_rows(MODULE, [row("ToDo")], allowed_item_types=[{"item_type": "DocType"}])
		add_site_sidebar_item(MODULE, {"type": "Link", "link_type": "Workspace", "link_to": "Website"})
		self.assertIsNone(get_customization(MODULE, None))

	def test_a_type_cannot_take_an_old_value_in_another_case(self):
		# Inserted directly: `make_type` cleans up by name, and MariaDB would match `doctype` to DocType.
		for name in ("Link", "section break", "doctype"):
			with self.subTest(name=name), self.assertRaises(frappe.ValidationError), system_write():
				frappe.get_doc(
					{
						"doctype": "Sidebar Item Type",
						"type_name": name,
						"module": "Desk",
						"permission_rule": "Always Visible",
					}
				).insert(ignore_permissions=True)

	def test_a_shipped_sidebar_cannot_use_another_apps_type(self):
		with self.assertRaises(frappe.ValidationError):
			self.ship_rows(MODULE, [row("ToDo"), {"item_type": "Test App Page", "label": "Leads"}])


class TestWhoSeesAnItem(ItemTypeTestCase):
	def labels(self) -> list[str]:
		return [item["label"] for item in resolve_sidebar(MODULE, frappe.session.user).items]

	def derive_sections_from_children(self) -> None:
		self.addCleanup(frappe.cache.delete_value, ITEM_TYPES_CACHE_KEY)
		self.addCleanup(
			frappe.db.set_value, "Sidebar Item Type", "Section", "permission_rule", "Always Visible"
		)
		frappe.db.set_value("Sidebar Item Type", "Section", "permission_rule", "Derived From Children")
		frappe.cache.delete_value(ITEM_TYPES_CACHE_KEY)

	def test_a_view_needs_its_doctype_readable(self):
		self.ship_rows(
			MODULE,
			[
				row("ToDo"),
				{"item_type": "View", "link_doctype": "Role", "link_to": "Guest", "label": "Roles"},
			],
		)
		frappe.set_user(USER)
		self.assertEqual(self.shown(), ["ToDo", "Guest"])

	def test_a_row_of_no_known_kind_shows_to_administrator_only(self):
		"""As `is_item_allowed` did: Administrator saw any kind, everyone else none they could not open."""
		self.ship_rows(MODULE, [row("ToDo"), row("Note")])
		item = frappe.qb.DocType("Sidebar Item")
		frappe.qb.update(item).set(item.item_type, "Test No Such Type").where(
			(item.parent == MODULE) & (item.link_to == "Note")
		).run()

		self.assertEqual(self.shown(), ["ToDo", "Note"])
		frappe.set_user(USER)
		self.assertEqual(self.shown(), ["ToDo"])

	def test_a_link_to_nothing_shows_to_nobody(self):
		kinds = ("DocType", "Page", "Report", "Workspace", "Dashboard")
		blank = [{"type": "Link", "link_type": kind, "label": f"Blank {kind}"} for kind in kinds]
		url = {"type": "Link", "link_type": "URL", "url": "https://example.com", "label": "Site"}
		self.ship_rows(MODULE, [*blank, row("ToDo"), url])

		for user in ("Administrator", USER):
			with self.subTest(user=user), self.set_user(user):
				self.assertEqual(self.labels(), ["ToDo", "Site"])

	def test_an_added_link_to_nothing_shows_to_nobody(self):
		self.ship_rows(MODULE, [row("ToDo")])
		added = [section("Mine", added=1), {**row("Note"), "link_to": None, "added": 1}]
		save_site_sidebar(MODULE, [row("ToDo"), *added])

		for user in ("Administrator", USER):
			with self.subTest(user=user), self.set_user(user):
				self.assertEqual(self.labels(), ["ToDo", "Mine"])

	def test_an_added_section_derived_from_its_children_still_shows(self):
		self.derive_sections_from_children()
		self.ship_rows(MODULE, [row("ToDo")])
		save_site_sidebar(MODULE, [row("ToDo"), section("Mine", added=1), row("Note", added=1, child=1)])

		frappe.set_user(USER)
		self.assertEqual(self.labels(), ["ToDo", "Mine", "Note"])

	def test_a_custom_type_without_its_code_shows_nothing(self):
		self.make_type("Test Codeless", "Desk", rule="Custom")
		self.ship_rows(MODULE, [row("ToDo"), {"item_type": "Test Codeless", "label": "X"}])
		frappe.set_user(USER)
		self.assertEqual([i["label"] for i in resolve_sidebar(MODULE, self.user).items], ["ToDo"])

	def test_derived_from_children_drops_a_section_holding_nothing_it_may_see(self):
		self.derive_sections_from_children()
		self.ship_rows(
			MODULE,
			[
				row("ToDo"),
				section("Locked"),
				row("Error Log", child=1),
				section("Open"),
				row("Note", child=1),
			],
		)
		frappe.set_user(make_user("test-sidebar-item-type-desk@example.com", ["Desk User"]).name)
		self.assertEqual(
			[i["label"] for i in resolve_sidebar(MODULE, frappe.session.user).items], ["ToDo", "Open", "Note"]
		)


class TestNotADeskShell(ItemTypeTestCase):
	def test_desk_gives_it_no_shell_and_its_module_keeps_its_own(self):
		self.ship_rows("Test Outside Desk", [row("ToDo")], not_a_desk_shell=1)
		self.assertEqual(list(get_sidebar_bases([MODULE])), [MODULE])

	def test_the_modules_old_layer_stays_with_the_desk_sidebar(self):
		from frappe.desk.doctype.custom_sidebar.address import SidebarAddress

		self.ship_rows(MODULE, [row("ToDo"), row("Note")])
		self.ship_rows("Test Outside Desk", [row("ToDo"), row("Note")], not_a_desk_shell=1)
		old = frappe.new_doc("Custom Sidebar").update({"module": MODULE, "user": ""})
		old.append("sidebar_items", {"type": "Link", "link_type": "DocType", "link_to": "Note"})
		old.append("sidebar_items", {"type": "Link", "link_type": "DocType", "link_to": "ToDo"})
		old.insert(ignore_permissions=True)

		self.assertFalse(SidebarAddress.of(sidebar=MODULE).shares_module_layer)
		self.assertEqual(self.shown(), ["Note", "ToDo"])
		outside = get_sidebar_layer("site", sidebar="Test Outside Desk")["items"]
		self.assertEqual([i["link_to"] for i in outside], ["ToDo", "Note"])

	def test_its_layers_still_customize_it(self):
		self.ship_rows("Test Outside Desk", [row("ToDo"), row("Note")], not_a_desk_shell=1)
		frappe.set_user(USER)
		items = get_sidebar_layer("user", sidebar="Test Outside Desk")["items"]
		self.assertEqual([i["link_to"] for i in items], ["ToDo", "Note"])
		save_sidebar_customization(sidebar="Test Outside Desk", items=json.dumps([items[1], items[0]]))
		after = get_sidebar_layer("user", sidebar="Test Outside Desk")["items"]
		self.assertEqual([i["link_to"] for i in after], ["Note", "ToDo"])


class TestTheUpgrade(ItemTypeTestCase):
	"""Rows as an older Frappe stored them, `type` and `link_type` with no item type, converted by
	the patch: every user sees what they saw, and every customization names what it named. Both
	columns are still fields, so the table has them on a fresh site too."""

	def store_as_before(self, parents: list[str], spell=lambda value: value) -> None:
		"""Store `parents`' rows the way an older Frappe did, each old value spelled by `spell`."""
		item = frappe.qb.DocType("Sidebar Item")
		rows = frappe.get_all(
			"Sidebar Item", filters={"parent": ["in", parents]}, fields=["name", "item_type", "link_doctype"]
		)
		for stored in rows:
			type, link_type = (spell(value) if value else value for value in payload_columns(stored))
			(
				frappe.qb.update(item)
				.set(item["type"], type)
				.set(item.link_type, link_type)
				.set(item.item_type, None)
				.set(item.link_doctype, None)
				.where(item.name == stored.name)
				.run()
			)
		# Older code left keys on shipped rows that nothing read.
		frappe.qb.update(item).set(item["key"], "stale").where(item.parent == MODULE).run()

	def test_a_layer_over_rows_spelled_otherwise_still_applies(self):
		"""A shipped row stored as `doctype` or `section break` changes identity when it is stored as
		its type; the layer naming it, by key and in an anchor, is re-pointed with it."""
		from frappe.patches.v16_0.convert_sidebar_item_types import execute

		self.ship_rows(MODULE, [row("ToDo"), section("Main"), row("Note")])
		frappe.set_user(USER)
		items = self.read()["items"]
		items[1]["label"] = "Everything"
		save_sidebar_customization(sidebar=MODULE, items=json.dumps([items[1], items[2], items[0]]))
		expected = [i["label"] for i in resolve_sidebar(MODULE, self.user).items]
		self.assertEqual(expected, ["Everything", "Note", "ToDo"])

		# The site as an older Frappe left it: rows spelled in lower case, and the layer naming them
		# by the identities that spelling gave.
		frappe.set_user("Administrator")
		spelled = {
			item_key(r): item_key({**r, "type": r.type.lower(), "link_type": (r.link_type or "").lower()})
			for r in get_sidebar_items([MODULE])[MODULE]
		}
		layer = get_customization(MODULE, self.user)
		for r in layer.sidebar_items:
			anchors = [{f: spelled.get(v, v) for f, v in a.items()} for a in json.loads(r.anchors or "[]")]
			frappe.db.set_value(
				"Sidebar Item", r.name, {"key": spelled.get(r.key, r.key), "anchors": json.dumps(anchors)}
			)
		self.store_as_before([MODULE, layer.name], spell=str.lower)

		execute()
		frappe.clear_cache(doctype="Sidebar")
		frappe.set_user(USER)
		after = resolve_sidebar(MODULE, self.user).items
		self.assertEqual([i["label"] for i in after], expected)
		self.assertEqual([i["key"] for i in after][1:], ["Link|DocType|Note||", "Link|DocType|ToDo||"])

	def test_an_added_section_in_odd_case_keeps_its_members_at_the_site_layer(self):
		self.check_an_added_section_in_odd_case("site")

	def test_an_added_section_in_odd_case_keeps_its_members_at_a_user_layer(self):
		self.check_an_added_section_in_odd_case("user")

	def check_an_added_section_in_odd_case(self, level: str):
		"""A section a layer added, stored as `SECTION BREAK` with no key, is named by its members'
		anchors through its spelling's hash; when it is stored as a Section, they follow it."""
		from frappe.patches.v16_0.convert_sidebar_item_types import execute

		self.ship_rows(MODULE, [row("ToDo"), row("Note")])
		editor = "Administrator" if level == "site" else USER
		frappe.set_user(editor)
		items = self.read(level)["items"]
		added = {**section("Favourites"), "added": 1, "collapsible": 1}
		save = save_site_sidebar if level == "site" else save_sidebar_customization
		save(sidebar=MODULE, items=json.dumps([items[0], added, {**items[1], "child": 1}]))
		frappe.set_user(USER)
		expected = [(i["label"], i["child"]) for i in resolve_sidebar(MODULE, self.user).items]
		self.assertEqual(expected, [("ToDo", 0), ("Favourites", 0), ("Note", 1)])

		# The layer as an older Frappe left it: the section spelled otherwise, its members anchored
		# by the hash that spelling gave.
		frappe.set_user("Administrator")
		layer = get_customization(MODULE, None if level == "site" else self.user)
		canonical = item_key({"type": "Section Break", "label": "Favourites"})
		spelled = item_key({"type": "SECTION BREAK", "label": "Favourites"})
		item = frappe.qb.DocType("Sidebar Item")
		for r in layer.sidebar_items:
			query = frappe.qb.update(item).set(
				item.anchors, (r.anchors or "").replace(canonical, spelled) or None
			)
			if r.added and r.label == "Favourites":
				query = (
					query.set(item["type"], "SECTION BREAK")
					.set(item.item_type, None)
					.set(item.link_doctype, None)
				)
			query.where(item.name == r.name).run()
		stored = frappe.get_all("Sidebar Item", filters={"parent": layer.name}, pluck="anchors")
		self.assertTrue(any(spelled in (anchors or "") for anchors in stored), stored)

		execute()
		frappe.clear_cache(doctype="Sidebar")
		frappe.set_user(USER)
		self.assertEqual(
			[(i["label"], i["child"]) for i in resolve_sidebar(MODULE, self.user).items], expected
		)

	def test_a_value_with_a_trailing_space_converts_on_its_own(self):
		"""A collation may read `DocType ` as `DocType`; the patch groups on the exact value."""
		from frappe.patches.v16_0.convert_sidebar_item_types import execute

		self.ship_rows(MODULE, [row("ToDo"), row("Note")])
		self.store_as_before([MODULE])
		item = frappe.qb.DocType("Sidebar Item")
		frappe.qb.update(item).set(item.link_type, "DocType ").where(
			(item.parent == MODULE) & (item.link_to == "Note")
		).run()

		execute()
		stored = frappe.get_doc("Sidebar", MODULE).items
		self.assertEqual([(r.item_type, r.link_doctype) for r in stored], [("DocType", "DocType")] * 2)

	def test_an_old_value_in_any_case_converts(self):
		"""MariaDB matched `doctype` to DocType and the old permission check lowercased it, so such a
		hand-edited row showed; the patch keeps it showing on Postgres too."""
		from frappe.patches.v16_0.convert_sidebar_item_types import execute

		self.ship_rows(MODULE, [row("ToDo"), section("Main")])
		item = frappe.qb.DocType("Sidebar Item")
		for name, type, link_type in zip(
			frappe.get_all("Sidebar Item", filters={"parent": MODULE}, order_by="idx asc", pluck="name"),
			("link", "SECTION BREAK"),
			("doctype", None),
			strict=True,
		):
			(
				frappe.qb.update(item)
				.set(item["type"], type)
				.set(item.link_type, link_type)
				.set(item.item_type, None)
				.set(item.link_doctype, None)
				.where(item.name == name)
				.run()
			)

		execute()
		stored = frappe.get_doc("Sidebar", MODULE).items
		self.assertEqual(
			[(r.item_type, r.link_doctype, r.type, r.link_type) for r in stored],
			[("DocType", "DocType", "Link", "DocType"), ("Section", None, "Section Break", None)],
		)
		frappe.set_user(USER)
		self.assertEqual(self.shown(), ["ToDo", None])

	def test_a_customized_sidebar_reads_the_same_after_the_patch(self):
		from frappe.patches.v16_0.convert_sidebar_item_types import execute

		url = {"type": "Link", "link_type": "URL", "url": "https://frappe.io", "label": "Docs"}
		page = {
			"type": "Link",
			"link_type": "Page",
			"link_to": "permission-manager",
			"route": "x",
			"label": "P",
		}
		self.ship_rows(MODULE, [section("Main"), row("ToDo", child=1), row("Note", child=1), url, page])
		frappe.set_user(USER)
		items = self.read()["items"]
		items[0]["label"] = "Everything"
		items[1]["hidden"] = 1
		added = [
			{"added": 1, "type": "Link", "link_type": "Report", "link_to": REPORT, "label": "Perms"},
			{"added": 1, "type": "Section Break", "label": "Mine", "collapsible": 1},
		]
		save_sidebar_customization(
			sidebar=MODULE, items=json.dumps([items[2], items[0], items[1], *items[3:], *added])
		)

		layer = get_customization(MODULE, self.user)
		before = (resolve_sidebar(MODULE, self.user).items, [item_key(r) for r in layer.sidebar_items])

		frappe.set_user("Administrator")
		self.store_as_before([MODULE, layer.name])
		execute()
		frappe.clear_cache(doctype="Sidebar")

		frappe.set_user(USER)
		layer = get_customization(MODULE, self.user)
		self.assertEqual(
			(resolve_sidebar(MODULE, self.user).items, [item_key(r) for r in layer.sidebar_items]), before
		)
		self.assertFalse(frappe.get_all("Sidebar Item", filters={"parent": MODULE, "key": ["is", "set"]}))
		# What the desk needs to route each kind, as the old rows gave it
		shown = {item["label"]: item for item in resolve_sidebar(MODULE, self.user).items}
		self.assertEqual(shown["Perms"]["report"]["report_type"], "Script Report")
		self.assertEqual((shown["P"]["link_type"], shown["P"]["route"]), ("Page", "x"))
		self.assertEqual((shown["Docs"]["type"], shown["Docs"]["link_type"]), ("Link", "URL"))
		self.assertEqual(
			(shown["Mine"]["type"], shown["Everything"]["link_type"]), ("Section Break", "DocType")
		)
