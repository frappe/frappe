# Copyright (c) 2026, Frappe Technologies and Contributors
# License: MIT. See LICENSE

"""Layers keyed by sidebar, stored as overrides and anchors, on a real site."""

import json
from unittest.mock import patch

import frappe
from frappe.desk.doctype.custom_sidebar.address import SidebarAddress
from frappe.desk.doctype.custom_sidebar.custom_sidebar import (
	CustomSidebar,
	add_site_sidebar_item,
	add_user_sidebar_item,
	drop_layers_saying_nothing,
	get_customization,
	get_sidebar_layer,
	reset_to_standard,
	reset_user_sidebar,
	save_layer,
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


class TestARowTheyCannotReadNow(SidebarLayersTestCase):
	"""A user's own customization of an item they lose read access to is still theirs: a save made
	while they cannot see it keeps it, and it holds again when access comes back."""

	def setUp(self):
		super().setUp()
		self.ship(MODULE, ["ToDo", "Role", "Note", "Module Def", "Event"])
		self.viewer = make_user(OTHER, ["Desk User", "System Manager"]).name
		self.addCleanup(frappe.delete_doc, "User", self.viewer, force=True, ignore_missing=True)

	def labelled(self) -> list[tuple[str, str]]:
		return [(i["link_to"], i["label"]) for i in resolve_sidebar(MODULE, frappe.session.user).items]

	def access(self, give: bool):
		frappe.set_user("Administrator")
		user = frappe.get_doc("User", self.viewer)
		user.add_roles("System Manager") if give else user.remove_roles("System Manager")
		frappe.clear_cache(user=self.viewer)
		frappe.set_user(self.viewer)

	def test_a_save_while_they_cannot_read_it_keeps_their_customization(self):
		frappe.set_user(self.viewer)
		items = {i["link_to"]: i for i in self.read()["items"]}
		items["Role"]["label"] = "People Roles"
		items["Module Def"]["hidden"] = 1
		save_sidebar_customization(
			sidebar=MODULE, items=[items[name] for name in ("Role", "ToDo", "Note", "Module Def", "Event")]
		)
		before = self.labelled()
		self.assertEqual(before[0], ("Role", "People Roles"))
		self.assertNotIn("Module Def", [name for name, _label in before])

		self.access(give=False)
		mine = self.read()["items"]
		self.assertNotIn("Role", [i["link_to"] for i in mine], "sanity: they cannot read Role now")
		for item in mine:
			item["hidden"] = int(item["hidden"] or item["link_to"] == "Note")
		save_sidebar_customization(sidebar=MODULE, items=mine)

		self.access(give=True)
		self.assertEqual(self.labelled(), [entry for entry in before if entry[0] != "Note"])

	def test_a_save_while_they_cannot_read_it_keeps_their_old_layers_customization(self):
		"""A layer stored before layers held only changes: the row is rewritten as one, in place."""
		old = frappe.new_doc("Custom Sidebar").update({"module": MODULE, "user": self.viewer})
		for name, label in (("Event", None), ("ToDo", None), ("Role", "People Roles"), ("Note", None)):
			old.append(
				"sidebar_items", {"type": "Link", "link_type": "DocType", "link_to": name, "label": label}
			)
		old.insert(ignore_permissions=True)

		frappe.set_user(self.viewer)
		before = self.labelled()
		self.assertEqual([name for name, _label in before][:4], ["Event", "ToDo", "Role", "Note"])

		self.access(give=False)
		mine = self.read()["items"]
		for item in mine:
			item["hidden"] = int(item["hidden"] or item["link_to"] == "Note")
		save_sidebar_customization(sidebar=MODULE, items=mine)

		self.access(give=True)
		self.assertEqual(self.labelled(), [entry for entry in before if entry[0] != "Note"])

	def test_a_row_naming_what_no_sidebar_holds_is_still_dropped(self):
		frappe.set_user(self.viewer)
		items = {i["link_to"]: i for i in self.read()["items"]}
		items["Event"]["label"] = "Meetings"
		save_sidebar_customization(sidebar=MODULE, items=list(items.values()))

		frappe.set_user("Administrator")
		self.ship(MODULE, ["ToDo", "Role", "Note", "Module Def"])

		frappe.set_user(self.viewer)
		save_sidebar_customization(sidebar=MODULE, items=self.read()["items"])
		self.assertEqual(get_customization(MODULE, self.viewer).sidebar_items, [])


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

	def old_layers(self):
		"""The module's layers from before layers were keyed by sidebar, which reach both sidebars:
		the site hides File, and the user renames Event. Both are items of the second sidebar."""
		site = frappe.new_doc("Custom Sidebar").update({"module": MODULE, "user": ""})
		site.append("sidebar_items", {"type": "Link", "link_type": "DocType", "link_to": "File", "hidden": 1})
		site.insert(ignore_permissions=True)

		mine = frappe.new_doc("Custom Sidebar").update({"module": MODULE, "user": self.user})
		mine.append(
			"sidebar_items", {"type": "Link", "link_type": "DocType", "link_to": "Event", "label": "My Event"}
		)
		mine.insert(ignore_permissions=True)
		return site, mine

	def second_as_the_user_sees_it(self) -> list[tuple]:
		frappe.set_user(USER)
		shown = [(i["link_to"], i["label"]) for i in resolve_sidebar(self.second, USER).items]
		frappe.set_user("Administrator")
		return shown

	def assert_the_second_sidebar_keeps_them(self, write):
		old = self.old_layers()
		self.assertEqual(self.second_as_the_user_sees_it(), [("Event", "My Event")])

		write()

		self.assertEqual(self.second_as_the_user_sees_it(), [("Event", "My Event")])
		for layer in old:
			self.assertFalse(frappe.db.get_value("Custom Sidebar", layer.name, "sidebar"))

	def test_a_site_save_of_the_first_keeps_the_modules_layer_for_the_second(self):
		self.assert_the_second_sidebar_keeps_them(
			lambda: save_site_sidebar(sidebar=self.first, items=self.read("site", self.first)["items"])
		)

	def test_a_public_workspace_keeps_the_modules_layer_for_the_second(self):
		page = {
			"type": "Link",
			"link_type": "Workspace",
			"link_to": "Test Layers Shared Page",
			"label": "Page",
		}
		self.assert_the_second_sidebar_keeps_them(lambda: add_site_sidebar_item(MODULE, page))

	def test_a_user_save_of_the_first_keeps_the_modules_layer_for_the_second(self):
		def write():
			frappe.set_user(USER)
			save_sidebar_customization(sidebar=self.first, items=self.read(sidebar=self.first)["items"])
			frappe.set_user("Administrator")

		self.assert_the_second_sidebar_keeps_them(write)

	def test_a_private_page_keeps_the_modules_layer_for_the_second(self):
		page = {"type": "Link", "link_type": "Workspace", "link_to": "Test Layers Own Page", "label": "Mine"}
		self.assert_the_second_sidebar_keeps_them(lambda: add_user_sidebar_item(MODULE, self.user, page))

	def test_the_first_sidebar_starts_from_a_copy_of_the_modules_layer(self):
		_site, mine = self.old_layers()
		frappe.set_user(USER)
		save_sidebar_customization(sidebar=self.first, label="Mine")

		own = SidebarAddress.of(self.first).layer(self.user)
		self.assertNotEqual(own.name, mine.name)
		self.assertEqual((own.label, [r.link_to for r in own.sidebar_items]), ("Mine", ["Event"]))

	def test_a_new_link_reaches_every_sidebar_while_the_module_layer_is_shared(self):
		self.old_layers()
		frappe.set_user(USER)
		save_sidebar_customization(sidebar=self.first, items=[{"key": key("Note")}])
		frappe.set_user("Administrator")

		page = {
			"type": "Link",
			"link_type": "URL",
			"url": "https://example.com/handbook",
			"label": "Handbook",
		}
		add_user_sidebar_item(MODULE, self.user, page)

		frappe.set_user(USER)
		for shell in (self.first, self.second):
			labels = [i["label"] for i in resolve_sidebar(shell, USER).items]
			self.assertIn("Handbook", labels, shell)

	def test_a_reset_holds_after_its_last_page_goes(self):
		"""The empty layer a reset leaves in front of the module's layer is not cleaned away."""
		self.old_layers()
		frappe.set_user(USER)
		reset_user_sidebar(sidebar=self.first)
		frappe.set_user("Administrator")

		drop_layers_saying_nothing([SidebarAddress.of(self.first).layer(self.user).name])

		frappe.set_user(USER)
		self.assertEqual([i["label"] for i in resolve_sidebar(self.first, USER).items], ["ToDo", "Note"])

	def test_reset_to_standard_of_one_sidebar_holds_while_the_module_layer_is_shared(self):
		site, _mine = self.old_layers()
		reset_to_standard(sidebar=self.second)

		self.assertTrue(frappe.db.exists("Custom Sidebar", site.name))
		self.assertEqual(self.second_as_the_user_sees_it(), [("Event", "Event"), ("File", "File")])

	def test_one_layer_per_sidebar_and_level_is_enforced_in_the_schema(self):
		for user in (self.user, None):
			with self.subTest(user=user):
				SidebarAddress.of(self.first).new_layer(user).insert(ignore_permissions=True)
				duplicate = SidebarAddress.of(self.first).new_layer(user)
				# Postgres aborts the transaction on the refused insert; the next subtest needs it.
				frappe.db.savepoint("duplicate_layer")
				try:
					# Frappe 16 on Postgres raises the violation raw (see `write_layer`).
					with self.assertRaises(Exception) as refused:
						duplicate.db_insert()
					raced = isinstance(
						refused.exception, frappe.DuplicateEntryError | frappe.UniqueValidationError
					)
					self.assertTrue(raced or frappe.db.is_duplicate_entry(refused.exception))
				finally:
					frappe.db.rollback(save_point="duplicate_layer")

	def test_a_racing_first_save_is_told_to_reload(self):
		"""Two first saves of one layer: the second finds the first's row through the unique index
		and is refused with the stale-save message, not a database error. The request can still
		use the database afterwards, which on Postgres takes a savepoint."""
		first = SidebarAddress.of(self.first).new_layer(self.user).insert(ignore_permissions=True)

		# What a request that looked before the other's insert committed sees: no layer yet, and
		# `validate_unique` cannot see the other's uncommitted row either.
		with (
			patch.object(SidebarAddress, "own_layer_name", return_value=None),
			patch.object(CustomSidebar, "validate_unique"),
		):
			with self.assertRaises(frappe.TimestampMismatchError):
				save_layer(SidebarAddress.of(self.first), self.user, [{"key": key("Note")}])

		self.assertEqual(
			frappe.get_all("Custom Sidebar", {"sidebar": self.first, "user": self.user}, pluck="name"),
			[first.name],
		)

	def test_deleting_the_second_sidebar_leaves_the_module_layer_to_the_first(self):
		site, _mine = self.old_layers()
		frappe.set_user(USER)
		save_sidebar_customization(sidebar=self.second, items=[{"key": key("File")}])
		frappe.set_user("Administrator")

		frappe.delete_doc("Sidebar", self.second, force=True)
		self.assertTrue(frappe.db.exists("Custom Sidebar", site.name))
		self.assertFalse(frappe.db.exists("Custom Sidebar", {"sidebar": self.second}))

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

	def test_a_sidebar_of_another_module_is_refused(self):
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
