# Copyright (c) 2026, Frappe Technologies and contributors
# For license information, please see license.txt

from frappe.model.document import Document

# What a row said before item types were records: `type` (Link, Section Break, Spacer) and
# `link_type`, which named the kind of link and the DocType `link_to` points at in one column.
# Import and every writer still accept them, the desk's payload still speaks them, and a stored
# row keeps them filled (`set_legacy_columns`) for code that reads them.
PAYLOAD_FIELDS = ("type", "link_type")

# The item types whose payload `type` is not their own name.
UNLINKED_PAYLOAD_TYPES = {"Section": "Section Break", "Spacer": "Spacer"}
# The kinds `link_type` could name. Each is `type: Link` in the payload.
DESK_LINK_TYPES = ("DocType", "Page", "Report", "Workspace", "Dashboard", "URL")

# The old values by their lower case. MariaDB compares them case-insensitively and the old permission
# check lowercased `link_type`, so a row stored as `doctype` worked; on Postgres only this keeps it.
OLD_VALUES = {value.lower(): value for value in ("Link", "Section Break", "Spacer", *DESK_LINK_TYPES)}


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
		item_type: DF.Link | None
		keep_closed: DF.Check
		key: DF.Data | None
		label: DF.Data | None
		link_doctype: DF.Link | None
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

	def __setup__(self):
		# Runs for every row built from a dict, before links are validated, so a row written in the
		# old shape is a row of its item type by then.
		set_item_type(self.__dict__)


def set_item_columns(rows, previous_rows=()) -> None:
	"""Fill both shapes on every row about to be stored, on every save and every import. An import
	skips the link checks that fetch a blank `link_doctype` from the item type, so it is filled here
	as well.

	`previous_rows` are the same rows as last stored. Code that still edits `type` / `link_type` on
	a stored row, and not `item_type`, means what it says: the item columns follow the old ones.
	"""
	from frappe.desk.doctype.sidebar_item_type.sidebar_item_type import get_item_types

	types = get_item_types()
	previous = {row.name: row for row in previous_rows}
	for row in rows:
		before = previous.get(row.name)
		if old_columns_edited(row, before):
			row.item_type = row.link_doctype = None
		set_item_type(row.__dict__)
		if before and before.item_type != row.item_type and before.link_doctype == row.link_doctype:
			# The old kind's, which the new kind may not take.
			row.link_doctype = None
		if row.item_type in types and not row.link_doctype:
			row.link_doctype = types[row.item_type].target_doctype
		set_legacy_columns(row.__dict__)


def old_columns_edited(row, previous) -> bool:
	"""Whether `type` / `link_type` changed on a stored row while `item_type` / `link_doctype` did not."""
	if not previous:
		return False

	old = [(each.get("type"), each.get("link_type")) for each in (row, previous)]
	new = [(each.get("item_type"), each.get("link_doctype")) for each in (row, previous)]
	return old[0] != old[1] and new[0] == new[1]


def set_item_type(row: dict) -> None:
	"""Store a row written with `type` / `link_type` as `item_type` / `link_doctype`.

	A row that names its `item_type` keeps it. A row that does not is converted: Section Break
	becomes Section, a link becomes its `link_type`. A row naming neither but linking somewhere
	is a DocType link, which is what the old columns' defaults made it.
	"""
	if row.get("item_type"):
		return

	legacy = [row.get(field) for field in PAYLOAD_FIELDS]
	if not any(legacy):
		if not row.get("link_to"):
			return
		legacy = ["Link", "DocType"]

	row["item_type"], link_doctype = as_item_type_columns(*legacy)
	row["link_doctype"] = row.get("link_doctype") or link_doctype


def set_legacy_columns(row: dict) -> None:
	"""Fill `type` / `link_type` from `item_type`, the values a row had before item types.

	A type with no old equivalent, such as View or an app's own, is a Link with no `link_type`:
	a guessed kind would send code that reads it to the wrong place.
	"""
	type, link_type = payload_columns(row)
	if type not in ("Link", "Section Break", "Spacer"):
		type, link_type = "Link", None

	row["type"], row["link_type"] = type, link_type


def as_item_type_columns(type: str | None, link_type: str | None) -> tuple[str | None, str | None]:
	"""The `item_type` and `link_doctype` for a row that says `type` and `link_type`, whatever case
	it spells the old values in."""
	type, link_type = (
		OLD_VALUES.get(value.strip().lower(), value) if value else value for value in (type, link_type)
	)
	if type in ("Section Break", "Spacer"):
		return ("Section" if type == "Section Break" else type), link_type

	if type and type != "Link":
		return type, link_type

	if link_type == "URL":
		return "URL", None

	return link_type or None, link_type or None


def item_type_columns(row) -> tuple[str | None, str | None]:
	"""The `item_type` and `link_doctype` of `row`, a stored row or a payload entry."""
	if row.get("item_type"):
		return row.get("item_type"), row.get("link_doctype")

	return as_item_type_columns(row.get("type"), row.get("link_type"))


def payload_columns(row) -> tuple[str | None, str | None]:
	"""The `type` and `link_type` the desk reads for `row`, a stored row or a payload entry.

	A desk link kind is `type: Link` with the kind as `link_type`, a section is a Section Break, and
	any other kind, such as View, is its own `type` with its `link_doctype`. So converted rows read
	exactly as they did, and identities built from these columns (`sidebar.item_key`) do not move.
	"""
	item_type = row.get("item_type")
	if not item_type:
		return row.get("type"), row.get("link_type")

	link_doctype = row.get("link_doctype")
	if item_type in UNLINKED_PAYLOAD_TYPES:
		return UNLINKED_PAYLOAD_TYPES[item_type], link_doctype

	if item_type == "URL":
		return "Link", "URL"

	if item_type in DESK_LINK_TYPES:
		return "Link", link_doctype or item_type

	return item_type, link_doctype


def as_payload_shape(row: dict) -> dict:
	"""A copy of `row`, a client's or a stored one, with `type` / `link_type` as the payload says them."""
	type, link_type = payload_columns(row)
	shaped = {key: value for key, value in row.items() if key not in ("item_type", "link_doctype")}
	return {**shaped, "type": type, "link_type": link_type}


def as_payload_row(row: dict) -> dict:
	"""`row` with `type` / `link_type` in place of `item_type` / `link_doctype`."""
	row["type"], row["link_type"] = payload_columns(row)
	row.pop("item_type", None)
	row.pop("link_doctype", None)
	return row
