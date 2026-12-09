# Copyright (c) 2015, Frappe Technologies and contributors
# License: MIT. See LICENSE

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.website.path_resolver import validate_path


class PortalSettings(Document):
	_DOCTYPE_NAME = "Portal Settings"

	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF
		from frappe.website.doctype.portal_menu_item.portal_menu_item import PortalMenuItem

		custom_menu: DF.Table[PortalMenuItem]
		default_portal_home: DF.Data | None
		default_role: DF.Link | None
		hide_standard_menu: DF.Check
		menu: DF.Table[PortalMenuItem]
	# end: auto-generated types

	def get_all_menu_items(self):
		"""Return standard + custom menu items, tolerating unset (None) tables."""
		return (self.get("menu") or []) + (self.get("custom_menu") or [])

	def init_menu_tables(self):
		"""Coerce unset (None) menu tables to empty lists.

		`save()` iterates child tables directly, so a None table blows up in
		`update_child_table` before any of our own validation runs.
		"""
		for fieldname in ("menu", "custom_menu"):
			if self.get(fieldname) is None:
				self.set(fieldname, [])

	def add_item(self, item):
		"""insert new portal menu item if route is not set, or role is different"""
		exists = [d for d in (self.get("menu") or []) if d.get("route") == item.get("route")]
		if exists and item.get("role"):
			if exists[0].role != item.get("role"):
				exists[0].role = item.get("role")
				return True
		elif not exists:
			item["enabled"] = 1
			self.append("menu", item)
			return True

	@frappe.whitelist(methods=["POST"])
	def reset(self):
		"""Restore defaults"""
		self.menu = []
		self.sync_menu()

	def sync_menu(self):
		"""Sync portal menu items"""
		self.init_menu_tables()
		dirty = False
		for item in frappe.get_hooks("standard_portal_menu_items"):
			if item.get("role") and not frappe.db.exists("Role", item.get("role")):
				frappe.get_doc({"doctype": "Role", "role_name": item.get("role"), "desk_access": 0}).insert()
			if self.add_item(item):
				dirty = True

		self.remove_deleted_doctype_items()
		if dirty:
			self.save()

	def on_update(self):
		self.clear_cache()

	def clear_cache(self):
		# make js and css
		# clear web cache (for menus!)
		frappe.clear_cache(user="Guest")

		from frappe.website.utils import clear_cache

		clear_cache()

		# clears role based home pages
		frappe.clear_cache()

	def remove_deleted_doctype_items(self):
		existing_doctypes = set(frappe.get_list("DocType", pluck="name"))
		for menu_item in self.get_all_menu_items():
			if menu_item.reference_doctype not in existing_doctypes:
				self.remove(menu_item)

	def validate(self):
		if frappe.request and self.default_portal_home:
			validate_path(self.default_portal_home)
		if self.default_role and self.has_value_changed("default_role"):
			role = frappe.db.get_value("Role", self.default_role, ["desk_access", "disabled"], as_dict=True)
			if role and (role.desk_access or role.disabled):
				frappe.throw(_("Default Role must be an enabled role without desk access"))
