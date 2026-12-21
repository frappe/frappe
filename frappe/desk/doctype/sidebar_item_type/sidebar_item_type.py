# Copyright (c) 2026, Frappe Technologies and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document

# The routes by which a shipped type reaches a site without a person editing it.
SYSTEM_WRITE_FLAGS = ("in_import", "in_fixtures", "in_migrate", "in_install", "in_patch")

# Names the desk's payload already uses for something else: `type` is `Link` for every desk link
# kind and `Section Break` for a section (see `sidebar_item.payload_columns`).
RESERVED_TYPE_NAMES = ("Link", "Section Break")

ITEM_TYPES_CACHE_KEY = "sidebar_item_types"


class SidebarItemType(Document):
	"""A kind of sidebar item, shipped by an app as a file beside the code that draws it."""

	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		addable: DF.Check
		module: DF.Link
		permission_rule: DF.Literal[
			"Readable DocType", "Permitted Page", "Derived From Children", "Always Visible", "Custom"
		]
		target_doctype: DF.Link | None
		type_name: DF.Data
	# end: auto-generated types

	def validate(self):
		self.validate_app_content()
		self.validate_type_name()

	def validate_app_content(self):
		"""Refuse writes outside developer mode or a system write: a type with no code cannot render."""
		if frappe.conf.developer_mode or any(frappe.flags.get(flag) for flag in SYSTEM_WRITE_FLAGS):
			return

		frappe.throw(
			_(
				"{0} is shipped by an app and can only be edited in developer mode. "
				"An app adds a kind of sidebar item by shipping this record with the code that draws it."
			).format(frappe.bold(self.name or self.type_name)),
			title=_("Not Editable"),
		)

	def validate_type_name(self):
		"""Refuse a name a row's old `type` / `link_type` reads as another kind, in any case: those
		values are matched case-insensitively (`sidebar_item.OLD_VALUES`). Frappe's own types keep
		their exact spelling."""
		from frappe.desk.doctype.sidebar_item.sidebar_item import OLD_VALUES

		folded = (self.type_name or "").strip().lower()
		reserved = folded in {name.lower() for name in RESERVED_TYPE_NAMES}
		if reserved or OLD_VALUES.get(folded, self.type_name) != self.type_name:
			frappe.throw(_("{0} is reserved. Pick another name.").format(frappe.bold(self.type_name)))

	def on_update(self):
		self.export_type()

	def export_type(self):
		from frappe.modules.export_file import export_to_files

		if frappe.flags.in_import or not frappe.conf.developer_mode:
			return

		export_to_files(record_list=[[self.doctype, self.name]], record_module=self.module)

	def clear_cache(self):
		super().clear_cache()
		clear_item_types_cache()
		# Again once committed, so a request reading in between cannot cache the rows from before.
		frappe.db.after_commit.add(clear_item_types_cache)


def clear_item_types_cache() -> None:
	frappe.cache.delete_value(ITEM_TYPES_CACHE_KEY)
	# Every desk user's boot carries sidebars filtered by these rules.
	frappe.cache.delete_key("bootinfo")


def get_item_types() -> dict[str, frappe._dict]:
	"""Every item type on the site by name. One cached read."""
	return frappe.cache.get_value(ITEM_TYPES_CACHE_KEY, generator=load_item_types)


def load_item_types() -> dict[str, frappe._dict]:
	types = frappe.get_all(
		"Sidebar Item Type",
		fields=["name", "module", "target_doctype", "permission_rule", "addable"],
		order_by="name asc",
	)
	return {item_type.name: item_type for item_type in types}


def app_of_type(item_type: frappe._dict) -> str | None:
	"""The app that ships `item_type`, by the same rule that places a sidebar in an app."""
	from frappe.utils.modules import get_module_placement

	return get_module_placement(item_type.module)


def offered_item_types(sidebar: str | None = None, module: str | None = None) -> list[str]:
	"""The item types a layer may add to `sidebar`, or to `module`'s computed one. Every Add menu
	offers these and every save of a layer enforces them.

	A type is offered when it is addable, Frappe's or the sidebar's app's own, and in the
	sidebar's `allowed_item_types` when it names any. So a type another app ships never shows in
	desk, and nobody updates a desk sidebar when an app adds a type.
	"""
	app, allowed = sidebar_scope(sidebar, module)
	return [
		name
		for name, item_type in get_item_types().items()
		if item_type.addable
		and app_of_type(item_type) in ("frappe", app)
		and (not allowed or name in allowed)
	]


def sidebar_scope(sidebar: str | None, module: str | None) -> tuple[str | None, list[str]]:
	"""The app a sidebar belongs to, and the item types it narrows its layers to."""
	from frappe.utils.modules import get_module_placement

	shipped = sidebar and frappe.db.get_value("Sidebar", sidebar, ["app", "module"], as_dict=True)
	if not shipped:
		return (get_module_placement(module) if module else None), []

	allowed = frappe.get_all(
		"Sidebar Allowed Item Type",
		filters={"parenttype": "Sidebar", "parent": sidebar, "parentfield": "allowed_item_types"},
		pluck="item_type",
	)
	return shipped.app or (get_module_placement(shipped.module) if shipped.module else None), allowed
