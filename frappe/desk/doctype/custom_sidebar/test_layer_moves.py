# Copyright (c) 2026, Frappe Technologies and Contributors
# License: MIT. See LICENSE

"""A site layer stays on the sidebar it arranges unless the caller may edit both sidebars."""

import json

import frappe
from frappe.api import v1
from frappe.client import save as client_save
from frappe.client import set_value
from frappe.desk.doctype.custom_sidebar.address import SidebarAddress
from frappe.desk.doctype.custom_sidebar.custom_sidebar import save_site_sidebar
from frappe.desk.doctype.custom_sidebar.test_custom_sidebar import make_user
from frappe.desk.doctype.custom_sidebar.test_sidebar_layers import MODULE, SidebarLayersTestCase, key
from frappe.desk.form.save import savedocs

ROLE = "Test Sidebar Move Editor"
X_EDITOR = "test-sidebar-move-x@example.com"
MANAGER = "test-sidebar-move-manager@example.com"


class TestASiteLayerStaysOnItsSidebar(SidebarLayersTestCase):
	"""Sidebar X names its own editor roles, sidebar Y does not, so a Workspace Manager edits Y.

	`has_permission` reads the layer as submitted. Without a check of the layer as stored, an editor
	of one sidebar could rename another sidebar's layer onto theirs and save it.
	"""

	def setUp(self):
		super().setUp()
		if not frappe.db.exists("Role", ROLE):
			frappe.get_doc({"doctype": "Role", "role_name": ROLE, "desk_access": 1}).insert()
		self.x = self.ship(
			"Test Move Sidebar X", ["ToDo", "Note"], module=None, editor_roles=[{"role": ROLE}]
		)
		self.y = self.ship("Test Move Sidebar Y", ["ToDo", "Note"], module=None)
		for sidebar in (self.x, self.y):
			self.addCleanup(frappe.delete_doc, "Sidebar", sidebar, force=True, ignore_missing=True)
		self.x_editor = make_user(X_EDITOR, ["Desk User", ROLE]).name
		self.manager = make_user(MANAGER, ["Desk User", "Workspace Manager"]).name
		for user in (self.x_editor, self.manager):
			self.addCleanup(frappe.delete_doc, "User", user, force=True, ignore_missing=True)

	def site_layer(self, sidebar: str) -> str:
		frappe.set_user("Administrator")
		save_site_sidebar(sidebar=sidebar, items=[{"key": key("Note")}])
		return SidebarAddress.of(sidebar).layer(None).name

	def stored(self, name: str) -> tuple:
		return frappe.db.get_value("Custom Sidebar", name, ["sidebar", "module"])

	def assert_refused(self, user: str, name: str, change: dict):
		"""`user` cannot make `change` to layer `name` through any of the doors a document has."""
		before = self.stored(name)
		for door in (self.form, self.client_save, self.client_set_value, self.rest, self.plain_save):
			# Each door on its own: one that lets the move through must not change what the next sees.
			frappe.db.savepoint("layer_move")
			with self.subTest(door=door.__name__):
				frappe.set_user(user)
				with self.assertRaises(frappe.PermissionError):
					door(name, change)
			frappe.set_user("Administrator")
			frappe.db.rollback(save_point="layer_move")
			self.assertEqual(self.stored(name), before)

	def form(self, name: str, change: dict):
		doc = frappe.get_doc("Custom Sidebar", name).as_dict()
		savedocs(json.dumps({**doc, **change}, default=str), "Save")

	def client_save(self, name: str, change: dict):
		client_save({**frappe.get_doc("Custom Sidebar", name).as_dict(), **change})

	def client_set_value(self, name: str, change: dict):
		set_value("Custom Sidebar", name, change)

	def rest(self, name: str, change: dict):
		"""`PUT /api/resource/Custom Sidebar/<name>`, which `/api/v2/document` matches. It checks the
		layer as stored before the change, so it refused these moves before `check_site_layer_stays`."""
		frappe.local.form_dict = frappe._dict(data=json.dumps(change))
		v1.update_doc("Custom Sidebar", name)

	def plain_save(self, name: str, change: dict):
		doc = frappe.get_doc("Custom Sidebar", name)
		doc.update(change)
		doc.save()

	def test_an_editor_of_x_cannot_move_ys_layer_onto_x(self):
		self.assert_refused(self.x_editor, self.site_layer(self.y), {"sidebar": self.x})

	def test_an_editor_of_y_cannot_move_xs_layer_off_x_by_module(self):
		"""A Workspace Manager edits Y and the module's own sidebar, not X."""
		self.assert_refused(self.manager, self.site_layer(self.x), {"sidebar": None, "module": MODULE})

	def test_an_editor_of_y_cannot_move_xs_layer_onto_y(self):
		self.assert_refused(self.manager, self.site_layer(self.x), {"sidebar": self.y})

	def test_an_editor_of_y_cannot_take_xs_layer_as_their_own(self):
		"""Or move it in three saves: to their own layer, onto Y, and back to the site's."""
		self.assert_refused(self.manager, self.site_layer(self.x), {"user": self.manager})

	def test_an_editor_of_both_still_moves_a_layer(self):
		frappe.get_doc("User", self.manager).add_roles(ROLE)
		name = self.site_layer(self.y)

		frappe.set_user(self.manager)
		set_value("Custom Sidebar", name, "sidebar", self.x)
		self.assertEqual(self.stored(name), (self.x, None))

		set_value("Custom Sidebar", name, {"sidebar": None, "module": MODULE})
		self.assertEqual(self.stored(name), (None, MODULE))

	def test_a_workspace_manager_still_moves_a_layer_between_sidebars_nobody_else_edits(self):
		name = self.site_layer(self.y)

		frappe.set_user(self.manager)
		set_value("Custom Sidebar", name, {"sidebar": None, "module": MODULE})
		self.assertEqual(self.stored(name), (None, MODULE))

	def test_an_editor_of_x_still_saves_xs_layer(self):
		name = self.site_layer(self.x)

		frappe.set_user(self.x_editor)
		save_site_sidebar(sidebar=self.x, items=[{"key": key("Note")}, {"key": key("ToDo")}])
		doc = frappe.get_doc("Custom Sidebar", name)
		doc.label = "Renamed"
		doc.save()
		self.assertEqual(self.stored(name), (self.x, None))

	def test_a_sidebar_still_takes_over_its_modules_layer(self):
		"""The endpoint re-keys the module's site layer to the sidebar's (`writable_layer`). The
		layer was the module's, which only a Workspace Manager edits, so the save skips the check."""
		module_layer = frappe.new_doc("Custom Sidebar")
		module_layer.update({"module": MODULE, "user": ""})
		module_layer.insert(ignore_permissions=True)
		own = self.ship(MODULE, ["ToDo", "Note"], editor_roles=[{"role": ROLE}])

		frappe.set_user(self.x_editor)
		save_site_sidebar(sidebar=own, items=[{"key": key("Note")}])
		self.assertEqual(self.stored(module_layer.name), (own, MODULE))
