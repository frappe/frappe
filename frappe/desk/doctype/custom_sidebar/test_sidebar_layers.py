# Copyright (c) 2026, Frappe Technologies and Contributors
# License: MIT. See LICENSE

"""Layers keyed by sidebar, stored as overrides and anchors, on a real site."""

import json

import frappe
from frappe.desk.doctype.custom_sidebar.address import SidebarAddress
from frappe.desk.doctype.custom_sidebar.custom_sidebar import (
	get_customization,
	get_sidebar_layer,
	reset_to_standard,
	reset_user_sidebar,
	save_sidebar_customization,
	save_site_sidebar,
)
from frappe.desk.doctype.custom_sidebar.test_custom_sidebar import make_user
from frappe.desk.doctype.sidebar.sidebar import resolve_sidebar
from frappe.desk.doctype.sidebar.test_sidebar import sidebarless_module, system_write
from frappe.tests import IntegrationTestCase

MODULE = "Test Sidebar Layers"
USER = "test-sidebar-layers@example.com"
OTHER = "test-sidebar-layers-other@example.com"


def row(name: str, **extra) -> dict:
	return {"type": "Link", "link_type": "DocType", "link_to": name, "label": name, **extra}


def key(name: str) -> str:
	return f"Link|DocType|{name}||"


class SidebarLayersTestCase(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self.module = self.enterContext(sidebarless_module(MODULE))
		self.user = make_user(USER, ["System Manager"]).name
		self.addCleanup(frappe.delete_doc, "User", self.user, force=True, ignore_missing=True)

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.clear_cache()

	def ship(self, title: str, names: list[str], module: str | None = MODULE, **fields) -> str:
		"""A sidebar an app ships, as an import writes it."""
		doc = (
			frappe.get_doc("Sidebar", title)
			if frappe.db.exists("Sidebar", title)
			else frappe.new_doc("Sidebar")
		)
		doc.update({"title": title, "module": module, "app": "frappe", **fields})
		doc.set("items", [row(name) for name in names])
		with system_write():
			doc.save(ignore_permissions=True)
		frappe.clear_cache()
		return doc.name

	def shown(self, shell: str = MODULE) -> list[str]:
		return [item["link_to"] for item in resolve_sidebar(shell, frappe.session.user).items]

	def read(self, layer: str = "user", sidebar: str = MODULE) -> dict:
		return get_sidebar_layer(layer, sidebar=sidebar)


class TestTheAcceptance(SidebarLayersTestCase):
	def test_an_item_an_app_ships_later_lands_where_the_app_put_it(self):
		self.ship(MODULE, ["ToDo", "Note", "Event", "File"])

		frappe.set_user(USER)
		items = self.read()["items"]
		moved = [items[2], items[0], items[1], items[3]]
		save_sidebar_customization(sidebar=MODULE, items=json.dumps(moved))
		self.assertEqual(self.shown(), ["Event", "ToDo", "Note", "File"])
		self.assertEqual(len(get_customization(MODULE, self.user).sidebar_items), 1)

		frappe.set_user("Administrator")
		self.ship(MODULE, ["ToDo", "Note", "Event", "Contact", "File"])

		frappe.set_user(USER)
		self.assertEqual(self.shown(), ["Event", "ToDo", "Note", "Contact", "File"])


class TestOldLayersResolveAsBefore(SidebarLayersTestCase):
	def old_layer(self, user: str | None, names: list[str]):
		"""A layer as it was stored before: every row, in order, keyed by module."""
		doc = frappe.new_doc("Custom Sidebar")
		doc.update({"module": MODULE, "user": user or ""})
		for name in names:
			doc.append("sidebar_items", {"type": "Link", "link_type": "DocType", "link_to": name})
		doc.insert(ignore_permissions=True)
		return doc

	def test_a_whole_arrangement_still_puts_named_items_first(self):
		self.ship(MODULE, ["ToDo", "Note", "Event"])
		self.old_layer(self.user, ["Event", "ToDo", "Note"])
		self.ship(MODULE, ["ToDo", "Contact", "Note", "Event"])

		frappe.set_user(USER)
		self.assertEqual(self.shown(), ["Event", "ToDo", "Note", "Contact"])

	def test_the_next_save_rewrites_it_as_changes(self):
		self.ship(MODULE, ["ToDo", "Note", "Event"])
		old = self.old_layer(self.user, ["Event", "ToDo", "Note"])

		frappe.set_user(USER)
		save_sidebar_customization(sidebar=MODULE, items=json.dumps(self.read()["items"]))

		layer = get_customization(MODULE, self.user)
		self.assertEqual(layer.name, old.name)
		self.assertEqual(layer.sidebar, MODULE)
		self.assertEqual([r.link_to for r in layer.sidebar_items], ["Event"])
		self.assertEqual(self.shown(), ["Event", "ToDo", "Note"])

	def test_an_old_site_layer_under_a_new_user_layer(self):
		self.ship(MODULE, ["ToDo", "Note", "Event"])
		self.old_layer(None, ["Note", "ToDo", "Event"])

		frappe.set_user(USER)
		items = self.read()["items"]
		self.assertEqual([i["link_to"] for i in items], ["Note", "ToDo", "Event"])
		save_sidebar_customization(sidebar=MODULE, items=json.dumps([items[2], items[0], items[1]]))

		self.assertEqual(self.shown(), ["Event", "Note", "ToDo"])


class TestAUserWhoCannotSeeEverything(SidebarLayersTestCase):
	"""The site arranges the whole sidebar, and a user who cannot open some of it is shown the
	site's arrangement of the rest: at boot, and when they open the editor."""

	NAMES = ("ToDo", "Role", "Note", "Module Def", "Event", "Report")

	def setUp(self):
		super().setUp()
		self.ship(MODULE, list(self.NAMES))
		self.viewer = make_user(OTHER, ["Desk User"]).name
		self.addCleanup(frappe.delete_doc, "User", self.viewer, force=True, ignore_missing=True)

		frappe.set_user(self.viewer)
		self.visible = self.shown()
		frappe.set_user("Administrator")
		self.assertLess(len(self.visible), len(self.NAMES), "sanity: some rows are not theirs to see")
		self.assertTrue(self.visible, "sanity: some rows are")

	def expected(self, order: list[str]) -> list[str]:
		return [name for name in order if name in self.visible]

	def test_a_site_layer_reads_the_same_for_them_at_boot_and_in_the_editor(self):
		order = list(reversed(self.NAMES))
		save_site_sidebar(sidebar=MODULE, items=[row(name) for name in order])

		frappe.set_user(self.viewer)
		self.assertEqual(self.shown(), self.expected(order))
		self.assertEqual([i["link_to"] for i in self.read()["items"]], self.expected(order))

	def test_an_old_site_layer_saved_again_still_reads_the_same_for_them(self):
		old = frappe.new_doc("Custom Sidebar").update({"module": MODULE, "user": ""})
		for name in reversed(self.NAMES):
			old.append("sidebar_items", {"type": "Link", "link_type": "DocType", "link_to": name})
		old.insert(ignore_permissions=True)

		frappe.set_user(self.viewer)
		before = self.shown()

		frappe.set_user("Administrator")
		save_site_sidebar(sidebar=MODULE, items=self.read("site")["items"])
		self.assertTrue(json.loads(get_customization(MODULE, None).sidebar_items[0].anchors) is not None)

		frappe.set_user(self.viewer)
		self.assertEqual(self.shown(), before)

	def test_their_own_layer_over_it(self):
		order = list(reversed(self.NAMES))
		save_site_sidebar(sidebar=MODULE, items=[row(name) for name in order])

		frappe.set_user(self.viewer)
		mine = self.read()["items"]
		moved = [mine[-1], *mine[:-1]]
		save_sidebar_customization(sidebar=MODULE, items=moved)
		self.assertEqual(self.shown(), [i["link_to"] for i in moved])

	def test_a_row_the_site_added_that_they_cannot_open_stays_off_their_sidebar(self):
		hidden_from_them = next(name for name in self.NAMES if name not in self.visible)
		order = [name for name in self.NAMES if name != hidden_from_them]
		added = {
			"added": 1,
			"type": "Link",
			"link_type": "DocType",
			"link_to": hidden_from_them,
			"label": "Mine",
		}
		save_site_sidebar(sidebar=MODULE, items=[*[row(name) for name in reversed(order)], added])

		frappe.set_user(self.viewer)
		self.assertNotIn(hidden_from_them, self.shown())
		self.assertNotIn(hidden_from_them, [i["link_to"] for i in self.read()["items"]])


class TestStaleSaves(SidebarLayersTestCase):
	def setUp(self):
		super().setUp()
		self.ship(MODULE, ["ToDo", "Note", "Event"])

	def test_a_save_over_a_layer_saved_since_fails(self):
		frappe.set_user(USER)
		opened = self.read()
		save_sidebar_customization(sidebar=MODULE, items=[{"key": key("Event")}], modified=opened["modified"])

		with self.assertRaises(frappe.TimestampMismatchError):
			save_sidebar_customization(
				sidebar=MODULE, items=[{"key": key("Note")}], modified=opened["modified"]
			)

		self.assertEqual(self.shown()[0], "Event")

	def test_a_user_save_over_a_site_change_fails(self):
		frappe.set_user(USER)
		opened = self.read()

		frappe.set_user("Administrator")
		save_site_sidebar(sidebar=MODULE, items=[{"key": key("Note"), "hidden": 1}])

		frappe.set_user(USER)
		with self.assertRaises(frappe.TimestampMismatchError):
			save_sidebar_customization(
				sidebar=MODULE,
				items=opened["items"],
				modified=opened["modified"],
				site_modified=opened["site_modified"],
			)

	def test_a_site_save_over_a_site_save_fails(self):
		opened = self.read("site")
		save_site_sidebar(sidebar=MODULE, items=[{"key": key("Event")}], modified=opened["modified"])

		with self.assertRaises(frappe.TimestampMismatchError):
			save_site_sidebar(sidebar=MODULE, items=[{"key": key("Note")}], modified=opened["modified"])

	def test_fresh_stamps_save_and_no_stamps_skip_the_check(self):
		frappe.set_user(USER)
		opened = self.read()
		save_sidebar_customization(
			sidebar=MODULE,
			items=[{"key": key("Event")}],
			modified=opened["modified"],
			site_modified=opened["site_modified"],
		)

		reopened = self.read()
		self.assertTrue(reopened["modified"])
		save_sidebar_customization(
			sidebar=MODULE, items=[{"key": key("Note")}], modified=reopened["modified"]
		)
		# an older client sends no stamp, and the last save wins as it always did
		save_sidebar_customization(sidebar=MODULE, items=[{"key": key("ToDo")}])
		self.assertEqual(self.shown()[0], "ToDo")


class TestTheSidebarBelow(SidebarLayersTestCase):
	def test_the_editor_reads_what_the_layer_below_says(self):
		"""For "Default: …", "Hidden for everyone" and Reset to default."""
		self.ship(MODULE, ["ToDo", "Note", "Event"])
		save_site_sidebar(
			sidebar=MODULE,
			items=[row("ToDo", label="Tasks"), row("Note", hidden=1), row("Event")],
		)

		frappe.set_user(USER)
		save_sidebar_customization(
			sidebar=MODULE, items=[row("ToDo", label="My tasks"), row("Note"), row("Event")]
		)
		state = self.read()

		mine = {i["link_to"]: i for i in state["items"]}
		below = {i["link_to"]: i for i in state["below"]}
		self.assertEqual((mine["ToDo"]["label"], below["ToDo"]["label"]), ("My tasks", "Tasks"))
		self.assertEqual((mine["Note"]["hidden"], below["Note"]["hidden"]), (0, 1))

	def test_the_site_layer_reads_the_base_below_it(self):
		self.ship(MODULE, ["ToDo", "Note"])
		save_site_sidebar(sidebar=MODULE, items=[row("ToDo", label="Tasks"), row("Note")])

		state = self.read("site")
		self.assertEqual(state["items"][0]["label"], "Tasks")
		self.assertEqual(state["below"][0]["label"], "ToDo")
		self.assertNotIn("site_modified", state)


class TestTwoSidebarsOnOneModule(SidebarLayersTestCase):
	def setUp(self):
		super().setUp()
		self.first = self.ship(MODULE, ["ToDo", "Note"])
		self.second = self.ship("Test Sidebar Layers Two", ["Event", "File"])
		self.addCleanup(frappe.delete_doc, "Sidebar", self.second, force=True, ignore_missing=True)

	def test_each_sidebar_has_its_own_layer(self):
		frappe.set_user(USER)
		save_sidebar_customization(sidebar=self.first, items=[{"key": key("Note")}])
		save_sidebar_customization(sidebar=self.second, items=[{"key": key("File")}])

		self.assertEqual(self.shown(self.first), ["Note", "ToDo"])
		self.assertEqual(self.shown(self.second), ["File", "Event"])
		self.assertEqual(frappe.db.count("Custom Sidebar", {"module": MODULE, "user": self.user}), 2)

	def test_a_module_layer_applies_to_both_until_one_has_its_own(self):
		old = frappe.new_doc("Custom Sidebar").update({"module": MODULE, "user": self.user})
		old.append("sidebar_items", {"type": "Link", "link_type": "DocType", "link_to": "File", "hidden": 1})
		old.insert(ignore_permissions=True)

		frappe.set_user(USER)
		self.assertEqual(self.shown(self.second), ["Event"])

		save_sidebar_customization(sidebar=self.second, items=self.read(sidebar=self.second)["items"])
		self.assertEqual(self.shown(self.second), ["Event"])
		self.assertIsNone(frappe.db.get_value("Custom Sidebar", old.name, "sidebar"))

		# the module's own sidebar takes the module's layer over on its first save
		save_sidebar_customization(sidebar=self.first, items=self.read(sidebar=self.first)["items"])
		self.assertEqual(frappe.db.get_value("Custom Sidebar", old.name, "sidebar"), self.first)

	def test_resetting_one_sidebar_leaves_the_other(self):
		frappe.set_user(USER)
		save_sidebar_customization(sidebar=self.first, items=[{"key": key("Note")}])
		save_sidebar_customization(sidebar=self.second, items=[{"key": key("File")}])

		reset_user_sidebar(sidebar=self.second)
		self.assertEqual(self.shown(self.first), ["Note", "ToDo"])
		self.assertEqual(self.shown(self.second), ["Event", "File"])

	def test_resetting_another_sidebar_keeps_the_modules_layer_for_its_own(self):
		old = frappe.new_doc("Custom Sidebar").update({"module": MODULE, "user": self.user})
		old.append("sidebar_items", {"type": "Link", "link_type": "DocType", "link_to": "Note", "hidden": 1})
		old.insert(ignore_permissions=True)

		frappe.set_user(USER)
		reset_user_sidebar(sidebar=self.second)

		self.assertTrue(frappe.db.exists("Custom Sidebar", old.name))
		self.assertEqual(self.shown(self.first), ["ToDo"])
		self.assertEqual(self.shown(self.second), ["Event", "File"])

	def test_a_module_wide_reset_needs_the_modules_curators(self):
		frappe.set_user(USER)
		with self.assertRaises(frappe.PermissionError):
			reset_to_standard(module=MODULE, sidebar=self.second)

		with self.assertRaises(frappe.ValidationError):
			SidebarAddress.of(self.second, "Users")


class TestASidebarWithNoModule(SidebarLayersTestCase):
	"""What an app that draws its own sidebar, such as CRM, customizes."""

	def setUp(self):
		super().setUp()
		self.app_sidebar = self.ship("Test App Drawn Sidebar", ["ToDo", "Note"], module=None)
		self.addCleanup(frappe.delete_doc, "Sidebar", self.app_sidebar, force=True, ignore_missing=True)

	def test_it_is_customized_by_name(self):
		frappe.set_user(USER)
		save_sidebar_customization(sidebar=self.app_sidebar, items=[{"key": key("Note")}])

		state = self.read(sidebar=self.app_sidebar)
		self.assertEqual([i["link_to"] for i in state["items"]], ["Note", "ToDo"])
		layer = SidebarAddress.of(self.app_sidebar).layer(self.user)
		self.assertEqual((layer.sidebar, layer.module), (self.app_sidebar, None))

	def test_its_editor_roles_decide_the_site_layer(self):
		manager = make_user(OTHER, ["Desk User", "Workspace Manager"]).name
		self.addCleanup(frappe.delete_doc, "User", manager, force=True, ignore_missing=True)
		frappe.get_doc("Role", "Sales Manager") if frappe.db.exists(
			"Role", "Sales Manager"
		) else frappe.get_doc({"doctype": "Role", "role_name": "Sales Manager"}).insert(
			ignore_permissions=True
		)
		doc = frappe.get_doc("Sidebar", self.app_sidebar)
		doc.append("editor_roles", {"role": "Sales Manager"})
		with system_write():
			doc.save(ignore_permissions=True)

		frappe.set_user(manager)
		with self.assertRaises(frappe.PermissionError):
			save_site_sidebar(sidebar=self.app_sidebar, items=[{"key": key("Note")}])

		frappe.set_user("Administrator")
		frappe.get_doc("User", manager).add_roles("Sales Manager")
		frappe.set_user(manager)
		save_site_sidebar(sidebar=self.app_sidebar, items=[{"key": key("Note")}])
		self.assertEqual(SidebarAddress.of(self.app_sidebar).layer(None).sidebar, self.app_sidebar)

	def test_deleting_it_takes_its_layers(self):
		frappe.set_user(USER)
		save_sidebar_customization(sidebar=self.app_sidebar, items=[{"key": key("Note")}])

		frappe.set_user("Administrator")
		frappe.delete_doc("Sidebar", self.app_sidebar, force=True)
		self.assertFalse(frappe.db.exists("Custom Sidebar", {"user": self.user, "sidebar": self.app_sidebar}))


class TestDeletingAModulesSidebar(SidebarLayersTestCase):
	def test_its_layers_go_back_to_the_module(self):
		self.ship(MODULE, ["ToDo", "Note"])
		frappe.set_user(USER)
		save_sidebar_customization(sidebar=MODULE, items=[{"key": key("Note"), "label": "Notebook"}])
		name = get_customization(MODULE, self.user).name

		frappe.set_user("Administrator")
		frappe.delete_doc("Sidebar", MODULE, force=True)
		self.assertEqual(frappe.db.get_value("Custom Sidebar", name, ["sidebar", "module"]), (None, MODULE))

	def test_reset_to_standard_by_sidebar_reaches_every_layer(self):
		self.ship(MODULE, ["ToDo", "Note"])
		save_site_sidebar(sidebar=MODULE, items=[{"key": key("Note")}])
		frappe.set_user(USER)
		save_sidebar_customization(sidebar=MODULE, items=[{"key": key("Note")}])

		frappe.set_user("Administrator")
		reset_to_standard(sidebar=MODULE)
		self.assertEqual(frappe.db.count("Custom Sidebar", {"module": MODULE}), 0)
