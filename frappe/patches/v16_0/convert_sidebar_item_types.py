import json
from collections import defaultdict

import frappe
from frappe.desk.doctype.sidebar.sidebar import is_linked, item_key
from frappe.desk.doctype.sidebar_item.sidebar_item import as_item_type_columns, set_legacy_columns

ROW_FIELDS = ["name", "parenttype", "type", "link_type", "link_to", "url", "filters", "route", "label", "key"]


def execute():
	"""Store every `Sidebar Item` written with `type` / `link_type` as `item_type` / `link_doctype`.

	It reads the old columns, which stay in the table, and it is safe to run again: only rows with
	no `item_type` are touched. Rows are grouped in Python on their exact values and updated by name,
	because a database collation may treat `DocType` and `DocType ` as one value.

	A converted row's key is blanked where it never meant anything, since a key is an identity from
	now on: on every shipped row, which nothing read a key of, and on a layer's linked rows, which
	are named by their columns. A layer's key for a section is its identity and stays.

	A row spelled the old way exactly keeps its identity (`sidebar.item_key`). One spelled otherwise,
	say `doctype`, is stored as its type, so its identity changes. That is so for a shipped row and
	for a row a layer added alike, and the layer rows naming either, by key or in an anchor, are
	re-pointed to the new identity. An identity follows from the row's spelling alone, so the same
	old identity becomes the same new one wherever it is named.

	Then `type` / `link_type` are written back from the item type on every row, which is what a save
	does from now on.
	"""
	if not (
		frappe.db.has_column("Sidebar Item", "type") and frappe.db.has_column("Sidebar Item", "link_type")
	):
		return

	rows = frappe.get_all("Sidebar Item", filters={"item_type": ["is", "not set"]}, fields=ROW_FIELDS)
	converted, renamed, unkeyed = defaultdict(list), {}, []
	for row in rows:
		if row.key and (row.parenttype == "Sidebar" or is_linked(row)):
			row.key = None
			unkeyed.append(row.name)

		item_type, link_doctype = as_item_type_columns(row.type, row.link_type)
		converted[(item_type, link_doctype)].append(row.name)
		before = item_key(row)
		after = item_key({**row, "item_type": item_type, "link_doctype": link_doctype})
		if before != after:
			renamed[before] = after

	update_by_name({"key": None}, unkeyed)
	for (item_type, link_doctype), names in converted.items():
		update_by_name({"item_type": item_type, "link_doctype": link_doctype}, names)

	repoint_layer_rows(renamed)
	fill_legacy_columns()


def repoint_layer_rows(renamed: dict[str, str]) -> None:
	"""Re-point the layer rows that name a row, by key or in an anchor, by an identity the conversion
	changed: a shipped row, or one a layer added, such as a section its members are anchored in."""
	if not renamed:
		return

	rows = frappe.get_all(
		"Sidebar Item", filters={"parenttype": "Custom Sidebar"}, fields=["name", "key", "anchors"]
	)
	for row in rows:
		values = {}
		if row.key in renamed:
			values["key"] = renamed[row.key]

		anchors = parsed(row.anchors)
		repointed = [
			{
				field: renamed.get(name, name) if isinstance(name, str) else name
				for field, name in anchor.items()
			}
			for anchor in anchors
		]
		if repointed != anchors:
			values["anchors"] = json.dumps(repointed)

		if values:
			frappe.db.set_value("Sidebar Item", row.name, values, update_modified=False)


def fill_legacy_columns() -> None:
	rows = frappe.get_all(
		"Sidebar Item",
		filters={"item_type": ["is", "set"]},
		fields=["name", "item_type", "link_doctype", "type", "link_type"],
	)
	stale = defaultdict(list)
	for row in rows:
		legacy = {"item_type": row.item_type, "link_doctype": row.link_doctype}
		set_legacy_columns(legacy)
		if (legacy["type"], legacy["link_type"]) != (row.type, row.link_type):
			stale[(legacy["type"], legacy["link_type"])].append(row.name)

	for (type, link_type), names in stale.items():
		update_by_name({"type": type, "link_type": link_type}, names)


def update_by_name(values: dict, names: list[str]) -> None:
	item = frappe.qb.DocType("Sidebar Item")
	for start in range(0, len(names), 500):
		query = frappe.qb.update(item)
		for field, value in values.items():
			query = query.set(item[field], value)
		query.where(item.name.isin(names[start : start + 500])).run()


def parsed(anchors) -> list:
	try:
		value = json.loads(anchors) if anchors else []
	except ValueError:
		return []
	return [anchor for anchor in value if isinstance(anchor, dict)] if isinstance(value, list) else []
