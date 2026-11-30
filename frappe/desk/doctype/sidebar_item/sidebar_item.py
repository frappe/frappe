# Copyright (c) 2026, Frappe Technologies and contributors
# For license information, please see license.txt

from frappe.model.document import Document


class SidebarItem(Document):
	_DOCTYPE_NAME = "Sidebar Item"

	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		added: DF.Check
		anchors: DF.Code | None
		child: DF.Check
		collapsible: DF.Check
		filters: DF.Code | None
		hidden: DF.Check
		icon: DF.Icon | None
		indent: DF.Check
		is_default_module: DF.Check
		keep_closed: DF.Check
		key: DF.Data | None
		label: DF.Data | None
		link_to: DF.DynamicLink | None
		link_type: DF.Literal["DocType", "Page", "Report", "Workspace", "Dashboard", "URL"]
		navigate_to_tab: DF.Autocomplete | None
		open_in_new_tab: DF.Check
		overrides: DF.Code | None
		parent: DF.Data
		parentfield: DF.Data
		parenttype: DF.Data
		route: DF.Data | None
		route_options: DF.Code | None
		show_arrow: DF.Check
		type: DF.Literal["Link", "Section Break", "Spacer"]
		url: DF.Data | None
	# end: auto-generated types

	pass
