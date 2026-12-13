# Copyright (c) 2026, Frappe Technologies and contributors
# For license information, please see license.txt

"""How a sidebar layer is stored and applied: as overrides and anchors, or as a whole arrangement.

A layer written by the editor's save stores only what it changes. A row names an item and lists
the fields it sets in `overrides`, and a row that moves an item says where in `anchors` ("after
X"). Everything else follows the layer below, so an item an app ships later lands where the app
put it. A layer stored before that holds the whole arrangement, and resolves by the old rule.

A desk sidebar is flat: a Section Break row, then the rows marked `child` under it, which is how
`nest_section_items` in the desk draws it. The anchor merge moves trees, so an anchored layer is
applied to the list as a tree (`nest`) and the result is written back flat (`flatten`). Section
membership is then where a row lands, not a flag every row restates: after a member is in the
section, after the section is beside it, and a section that moves carries its members.
"""

import json
from collections.abc import Callable

import frappe
from frappe import _
from frappe.desk.desk_views import DeskViews
from frappe.desk.doctype.sidebar.sidebar import LINKED_IDENTITY_FIELDS, is_computed_key, is_linked, item_key
from frappe.desk.doctype.sidebar_item.sidebar_item import as_payload_shape, payload_columns
from frappe.desk.layers import anchor_attempts, apply_layer
from frappe.model.document import Document
from frappe.utils import cint

SECTION = "Section Break"

# What a row carries when it is an item rather than a reference to one. These are the same fields
# a base item has, because an added item renders through the same code, with one exception:
# `is_default_module`. Only apps claim ownership; sites do not.
ADDED_ITEM_FIELDS = (
	"type",
	"label",
	"link_type",
	"link_to",
	"icon",
	"child",
	"indent",
	"collapsible",
	"keep_closed",
	"url",
	"show_arrow",
	"filters",
	"route",
	"route_options",
	"open_in_new_tab",
)

# What a reference row of a whole-arrangement layer overrides: a non-blank label or icon.
REFERENCE_FIELDS = ("label", "icon")

# What an anchored row may set on the item it names, by column. Not the identity columns, which
# name the item; not `child`, since membership travels as an anchor; not `is_default_module`, an
# app's claim. `hidden` is listed in `overrides` too, when a row has an opinion about it.
OVERRIDE_FIELDS = (
	"label",
	"icon",
	"indent",
	"collapsible",
	"keep_closed",
	"show_arrow",
	"route_options",
	"navigate_to_tab",
	"open_in_new_tab",
)
CHECK_FIELDS = ("indent", "collapsible", "keep_closed", "show_arrow", "open_in_new_tab")

# The boot payload's name for a column, where it is not the column's own.
PAYLOAD_NAME = {"navigate_to_tab": "tab"}


def resolve_rows(
	items: list[dict], layers: list[list], visible: Callable[[dict], bool] | None = None
) -> tuple[list[dict], dict[str, bool]]:
	"""Fold each layer's rows into `items` in order, returning the result and the hidden map.

	Each layer is applied by its own rule, so a site layer saved long ago and a user layer saved
	today resolve together.

	`visible` is for a merge over the whole sidebar on behalf of a user who cannot see all of it
	(`resolve_for_viewer`). An anchored layer was reduced against what its editor saw, so it is
	applied to everything. A whole-arrangement layer has always been applied to what the user
	can see, which decides what it names and whether it is only appends, so it still is; the
	rows the user cannot see wait at the end, and the caller drops them.
	"""
	resolved = [dict(item) for item in items]
	hidden = {item_key(item): bool(item.get("hidden")) for item in resolved}
	aliases = key_aliases(resolved)

	for rows in layers:
		rows = [by_fixed_key(row, aliases) for row in rows] if aliases else rows
		if visible is None or is_anchored(rows):
			resolved = apply_sidebar_layer(resolved, rows, hidden)
			continue

		shown = [item for item in resolved if visible(item)]
		unseen = [item for item in resolved if not visible(item)]
		resolved = apply_sidebar_layer(shown, rows, hidden) + unseen

	return resolved, hidden


def resolve_for_viewer(
	rows: list, layers: list[list], perm_ctx: DeskViews, check_permission: bool = True
) -> tuple[list[dict], dict[str, bool]]:
	"""A sidebar's base rows with `layers` applied, as one user is allowed to see it.

	An anchored layer is applied before the permission filter, never after: a site layer names
	its neighbours as the site's editor saw them, unfiltered, and an anchor naming an item this
	user cannot see would otherwise miss and leave the row somewhere else. Desk v2 filters after
	the merge for the same reason.

	Without an anchored layer the sidebar resolves as it always has, filtered first. That is also
	the cheaper path, since no item the user cannot see is shaped.

	An item a layer added is not checked here; the callers check it (`allowed_added_item`).
	"""
	from frappe.desk.doctype.sidebar.sidebar import filter_sidebar_items

	if not check_permission or not any(is_anchored(layer) for layer in layers):
		return resolve_rows(filter_sidebar_items(rows, perm_ctx, check_permission), layers)

	everything = filter_sidebar_items(rows, perm_ctx, keep_unseen=True)
	resolved, hidden = resolve_rows(everything, layers, is_seen)
	return [item for item in resolved if is_seen(item)], hidden


def is_seen(item: dict) -> bool:
	"""Whether a row reaches the viewer: one the permission filter kept, or one a layer added,
	which its callers check themselves (`allowed_added_item`)."""
	return bool(item.get("added")) or not item.get("unseen")


def key_aliases(items: list[dict]) -> dict[str, str]:
	"""The identity each item with a fixed key had before its app gave it one, mapped to the key.

	A layer saved before that names the item, and anchors to it, by its columns or its label's hash.
	Read through these, an app can key a row it already ships without detaching what was changed.
	"""
	aliases = {}
	for item in items:
		key = item.get("key")
		# A section's hash is its identity, not a fixed key, though a translated label recomputes it
		# differently.
		if not key or "|" in key or is_computed_key(key):
			continue
		if (computed := item_key({**item, "key": None})) != key:
			aliases[computed] = key
	return aliases


def by_fixed_key(row, aliases: dict[str, str]):
	"""`row` naming its item, and anchoring, by fixed key where it named one by an older identity.
	The next save stores the key itself."""
	named = item_key(row)
	attempts = anchor_attempts(row.get("anchors"))
	renamed = [{field: aliases.get(name, name) for field, name in attempt.items()} for attempt in attempts]
	if named not in aliases and renamed == attempts:
		return row

	copy = frappe._dict(row.as_dict() if isinstance(row, Document) else row)
	if named in aliases and not copy.get("added"):
		copy.key = aliases[named]
	if renamed != attempts:
		copy.anchors = json.dumps(renamed)
	return copy


def apply_sidebar_layer(items: list[dict], rows: list, hidden: dict[str, bool]) -> list[dict]:
	"""Apply one layer: by anchors when the editor's save wrote it, else as a whole arrangement."""
	if not is_anchored(rows):
		return apply_layer(items, rows, hidden, key=item_key, apply_row=apply_sidebar_row)

	placed = apply_layer(
		nest(items),
		rows,
		hidden,
		key=item_key,
		apply_row=apply_anchored_row,
		anchored=True,
		hidden_of=hidden_opinion,
		target_key=section_target,
	)
	return flatten(placed)


def is_anchored(rows: list) -> bool:
	"""Whether a layer stores only its changes. Every row the reducing save writes carries
	`anchors`, an empty list when the row does not move, and no older row does."""
	return any(row.get("anchors") is not None for row in rows)


# ---------------------------------------------------------------------------------------
# What one row does to the item it names
# ---------------------------------------------------------------------------------------


def apply_sidebar_row(row, item: dict | None) -> dict | None:
	"""Apply one row of a whole-arrangement layer to the item it names.

	An `added` row is an item, so it replaces whatever the list holds under that key. A reference
	overrides a non-blank label or icon, and states the item's section membership outright. A
	reference naming an item the list does not hold returns `None` and is skipped: an item the app
	deleted, or one this user may not see.
	"""
	if row.added:
		return shape_added_item(row)

	if item is None:
		return None

	return {**item, **overrides(row), "child": int(row.child or 0)}


def apply_anchored_row(row, item: dict | None) -> dict | None:
	"""Apply one row of an anchored layer: only the fields it lists in `overrides`.

	Membership is not set here. Where the row lands decides it (`nest`, `flatten`), so an added
	row standing in for an item already there keeps that item's section until it moves.
	"""
	if row.get("added"):
		return {**shape_added_item(row), "parent_key": item.get("parent_key") if item else None}

	if item is None:
		return None

	fields = overridden(row)
	if fields is None:
		return {**item, **overrides(row)}

	return {
		**item,
		**{PAYLOAD_NAME.get(field, field): row.get(field) for field in fields if field in OVERRIDE_FIELDS},
	}


def hidden_opinion(row) -> bool | None:
	"""What an anchored row says about hiding, or `None` when it leaves that to the layer below.

	So a user who only relabelled an item still loses it when the site later hides it.
	"""
	fields = overridden(row)
	if row.get("added") or fields is None or "hidden" in fields:
		return bool(row.get("hidden"))

	return None


def overrides(row) -> dict:
	"""What a whole-arrangement reference row overrides. An empty field overrides nothing."""
	return {field: row.get(field) for field in REFERENCE_FIELDS if row.get(field)}


def overridden(row) -> list[str] | None:
	"""The fields an anchored row sets, or `None` for a row with no list. Malformed is none."""
	raw = row.get("overrides")
	if raw is None:
		return None

	try:
		fields = json.loads(raw) if isinstance(raw, str) else raw
	except ValueError:
		return []

	return [field for field in fields if isinstance(field, str)] if isinstance(fields, list) else []


def shape_added_item(row) -> dict:
	"""Return an added row in the shape the boot payload uses for a base item.

	"The shape a base item uses" includes the report facts a Report row carries, which is why
	`attach_report` runs here too. Without it a report someone added to their own sidebar draws as
	a link with no route, while the identical row shipped by an app works.
	"""
	from frappe.desk.doctype.sidebar.sidebar import attach_report

	item = {field: row.get(field) for field in ADDED_ITEM_FIELDS}
	# A stored row says what it is with `item_type`; the payload still says it the old way.
	item["type"], item["link_type"] = payload_columns(row)
	item.update(
		{
			"key": item_key(row),
			"label": _(row.get("label")),
			"tab": row.get("navigate_to_tab"),
			"added": 1,
		}
	)
	attach_report(item, item["link_type"], row.get("link_to"))
	return item


# ---------------------------------------------------------------------------------------
# Sections as a tree
# ---------------------------------------------------------------------------------------


def is_section(item) -> bool:
	return item.get("type") == SECTION


def nest(items: list[dict]) -> list[dict]:
	"""Give each item the section it is drawn in as `parent_key`, by the desk's own rule.

	A `child` row belongs to the nearest section above it. A section is never a member, since the
	desk draws one level of nesting. Mutates the items, which every caller owns.

	A `child` row with no section above it is drawn at the top level, and is marked so `flatten`
	can leave its flag as it was.
	"""
	section = None
	for item in items:
		if is_section(item):
			section = item_key(item)
			item["parent_key"] = None
		else:
			item["parent_key"] = section if item.get("child") else None
			if item.get("child") and section is None:
				item["above_sections"] = 1

	return items


def flatten(items: list[dict]) -> list[dict]:
	"""Write a placed tree back as the flat list the desk draws: each section, then its members.

	`child` is set from where each row ended up, and `parent_key` is dropped, since it lives only
	for the length of a merge. The order is the order the desk draws, so a member that sat after
	an unrelated top-level row is drawn, and now listed, inside its section.

	A `child` row that sat above every section keeps its flag while it still does: the desk draws
	it at the top level either way, and a save should not rewrite what it did not change.
	"""
	sections = {item_key(item) for item in items if is_section(item)}
	members: dict[str, list[dict]] = {}
	top = []
	for item in items:
		parent = item.pop("parent_key", None)
		if parent in sections and not is_section(item):
			members.setdefault(parent, []).append(item)
		else:
			top.append(item)

	flat = []
	above_sections = True
	for item in top:
		above_sections = above_sections and not is_section(item)
		item["child"] = int(bool(item.pop("above_sections", 0)) and above_sections)
		flat.append(item)
		for member in members.get(item_key(item), []):
			member.pop("above_sections", None)
			member["child"] = 1
			flat.append(member)

	return flat


def section_target(item: dict, name: str, field: str, present: dict[str, dict]) -> str | None:
	"""Read an anchor the way a desk sidebar allows: only a section holds members, and a section
	never sits inside another one.

	A section anchored beside a member goes beside that member's section instead. That only
	happens when the member moved into a section after the anchor was written.
	"""
	target = present.get(name)
	if target is None:
		return None

	if field == "parent_key":
		return name if is_section(target) and not is_section(item) else None

	if is_section(item) and target.get("parent_key"):
		return target["parent_key"]

	return name


# ---------------------------------------------------------------------------------------
# The reduction: what a save stores
# ---------------------------------------------------------------------------------------


def reduce_arrangement(below: list[dict], below_hidden: dict[str, bool], sent: list[dict]) -> list[dict]:
	"""The smallest anchored layer that turns `below` into what the client sent.

	`sent` means what a save has always meant, the whole arrangement on screen: rows it names come
	first and in its order, and rows it leaves out follow (`arranged_by`). That arrangement is then
	compared with `below`, and only the differences are stored: a field the row changes, a hide,
	or a move. An item left as the layer below has it gets no row, so it keeps following that
	layer and the app.
	"""
	rows = [as_sent(row) for row in sent]
	desired, desired_hidden = arranged_by(below, below_hidden, rows)
	own = {item_key(row): row for row in rows if row.added}
	shown = {item_key(item): item for item in below}
	anchors = anchors_for(nest([dict(item) for item in below]), nest([dict(item) for item in desired]))

	layer = []
	for item in desired:
		key = item_key(item)
		if key in own:
			layer.append(own_row(own[key], anchors.get(key)))
		elif row := delta_row(item, shown[key], desired_hidden, below_hidden, anchors.get(key)):
			layer.append(row)

	return layer


def arranged_by(
	below: list[dict], below_hidden: dict[str, bool], rows: list[frappe._dict]
) -> tuple[list[dict], dict[str, bool]]:
	"""The arrangement `rows` produce over `below` by the whole-arrangement rule, and its hidden
	map. This is what every save meant before layers stored only their changes."""
	hidden = dict(below_hidden)
	shown = apply_layer([dict(item) for item in below], rows, hidden, key=item_key, apply_row=apply_sent_row)
	return flatten(nest(shown)), hidden


def as_sent(row: dict) -> frappe._dict:
	"""One row of a save: an added row narrowed to what it may carry, a reference as it came.

	A client may send a row as `item_type` / `link_doctype`; the save reads the payload's shape.
	"""
	row = as_payload_shape(row)
	if int(row.get("added") or 0):
		return frappe._dict(shape_row(row))

	return frappe._dict(row, hidden=int(row.get("hidden") or 0), added=0)


def apply_sent_row(row, item: dict | None) -> dict | None:
	"""What a sent row makes of the item it names. A row states its section membership."""
	if row.added:
		return shape_added_item(row)

	if item is None:
		return None

	return {**item, **sent_overrides(row), "child": int(row.get("child") or 0)}


def sent_overrides(row) -> dict:
	"""The fields a sent reference row sets, by payload name.

	A blank label or icon inherits, as it always has. Any other field the row carries is a value,
	checkboxes included; a field it does not carry is no opinion.
	"""
	values = {}
	for column in OVERRIDE_FIELDS:
		name = PAYLOAD_NAME.get(column, column)
		if name not in row and column not in row:
			continue

		value = row.get(name) if name in row else row.get(column)
		if column in REFERENCE_FIELDS and not value:
			continue

		values[name] = value

	return values


def delta_row(
	item: dict, below: dict, hidden: dict[str, bool], below_hidden: dict[str, bool], anchors: list | None
) -> dict | None:
	"""The row for an item this layer only references, or `None` when it changes nothing."""
	key = item_key(item)
	fields = [column for column in OVERRIDE_FIELDS if differs(column, item, below)]
	if hidden.get(key, False) != below_hidden.get(key, False):
		fields.append("hidden")

	if not fields and not anchors:
		return None

	row = identity_of(below)
	row.update(
		{
			"added": 0,
			"hidden": int(hidden.get(key, False)),
			"overrides": json.dumps(fields),
			"anchors": json.dumps(anchors or []),
		}
	)
	row.update(
		{column: item.get(PAYLOAD_NAME.get(column, column)) for column in fields if column != "hidden"}
	)
	return row


def own_row(row: frappe._dict, anchors: list | None) -> dict:
	"""A row this layer adds: the whole item, and where it goes."""
	return {**row, "anchors": json.dumps(anchors or [])}


def identity_of(item: dict) -> dict:
	"""The columns a stored reference names `item` by: a linked item's own, else its key. A linked
	item its app gave a fixed key is named by that key as well, since the key is its identity."""
	if is_linked(item):
		key = item_key(item)
		return {
			**{field: item.get(field) for field in LINKED_IDENTITY_FIELDS},
			"key": None if "|" in key else key,
		}

	return {
		"type": item.get("type"),
		"key": item_key(item),
		**dict.fromkeys(("link_type", "link_to", "url", "route")),
	}


def differs(column: str, item: dict, below: dict) -> bool:
	"""Whether `item` changes a field from `below`, treating a blank and a missing one as one."""
	name = PAYLOAD_NAME.get(column, column)
	sent, was = item.get(name), below.get(name)
	if column in CHECK_FIELDS:
		return cint(sent) != cint(was)

	return (sent or None) != (was or None)


def shape_row(row: dict) -> dict:
	"""Narrow one added row of a saved arrangement to what an added row may carry.

	The link columns are kept as real columns, so a rename repairs the row and the base item it
	might duplicate in one statement.
	"""
	shaped = {
		**{field: row.get(field) for field in LINKED_IDENTITY_FIELDS},
		**{field: row.get(field) for field in ADDED_ITEM_FIELDS},
		# A linked row names itself by its columns, so it cannot claim another item's fixed key.
		"key": None if is_linked(row) else row.get("key"),
		"hidden": int(row.get("hidden") or 0),
		"added": 1,
		"child": int(row.get("child") or 0),
	}
	# The boot payload calls this `tab`; the row uses the base row's column name.
	shaped["navigate_to_tab"] = row.get("navigate_to_tab") or row.get("tab")
	return shaped


# ---------------------------------------------------------------------------------------
# Anchors: which rows moved, and next to what
# ---------------------------------------------------------------------------------------


def anchors_for(below: list[dict], desired: list[dict]) -> dict[str, list[dict]]:
	"""Anchors for each row that has to move, and nothing for the rows that do not.

	Order is compared per section, and the rows to move are those outside the longest common
	subsequence, so the fewest rows move. A row anchors after its predecessor in the desired list,
	which has already been placed, since rows are placed in that order. A row at the front of its
	section anchors before the first row that is not moving. Then, whatever happens to its
	neighbours, a row that moved into a section falls back to the end of that section.
	"""
	below_groups = siblings(below)
	anchors: dict[str, list[dict]] = {}

	for parent, keys in siblings(desired).items():
		staying = longest_common(below_groups.get(parent, []), keys)
		for index, key in enumerate(keys):
			if key in staying:
				continue

			attempts = [{"after": keys[index - 1]}] if index else []
			if ahead := next((other for other in keys[index + 1 :] if other in staying), None):
				attempts.append({"before": ahead})
			if parent:
				attempts.append({"parent_key": parent})
			if attempts:
				anchors[key] = attempts

	return anchors


def siblings(items: list[dict]) -> dict[str | None, list[str]]:
	"""The keys under each section, in order. `None` is the top level."""
	groups: dict[str | None, list[str]] = {}
	for item in items:
		groups.setdefault(item.get("parent_key"), []).append(item_key(item))

	return groups


def longest_common(before: list[str], after: list[str]) -> set[str]:
	"""The largest set of keys that can keep their relative order. Quadratic, over one section's
	rows, on a save."""
	rows, columns = len(before), len(after)
	lengths = [[0] * (columns + 1) for _ in range(rows + 1)]

	for i in range(rows - 1, -1, -1):
		for j in range(columns - 1, -1, -1):
			if before[i] == after[j]:
				lengths[i][j] = lengths[i + 1][j + 1] + 1
			else:
				lengths[i][j] = max(lengths[i + 1][j], lengths[i][j + 1])

	common: set[str] = set()
	i = j = 0
	while i < rows and j < columns:
		if before[i] == after[j]:
			common.add(before[i])
			i, j = i + 1, j + 1
		elif lengths[i + 1][j] >= lengths[i][j + 1]:
			i += 1
		else:
			j += 1

	return common
