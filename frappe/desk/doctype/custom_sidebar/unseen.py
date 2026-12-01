# Copyright (c) 2026, Frappe Technologies and contributors
# For license information, please see license.txt

"""What a user's save keeps of the items their editor did not show them.

A user's editor shows only what they may read, and a save stores the changes from that
(`arrangement.reduce_arrangement`). Their layer may also say something about an item they cannot
read now: a change made while they could, or a move of another item next to it. That is still
theirs, and should hold again when access comes back, so a save keeps it.

What they can see is reduced exactly as before, so a save changes nothing on their screen. Each
item they cannot see is then put back where their layer has it now, beside the same sibling. It is
given a row when the reduced layer would put it elsewhere or drop what their layer set on it. An
anchored layer is applied before the permission filter at boot, so the row holds for them.
"""

from frappe.desk.doctype.custom_sidebar.arrangement import (
	arranged_by,
	as_sent,
	delta_row,
	nest,
	own_row,
	reduce_arrangement,
	resolve_rows,
	section_target,
	siblings,
)
from frappe.desk.doctype.sidebar.sidebar import item_key
from frappe.desk.layers import anchor_attempts, place, place_by_anchors

# An item's place among its siblings: its section, the sibling before it and the siblings after it.
Place = tuple[str | None, str | None, list[str]]


def reduce_for_viewer(
	below: list[dict],
	below_hidden: dict[str, bool],
	sent: list[dict],
	*,
	seen: set[str],
	base: list[dict],
	levels: list[list],
	stored: list,
) -> list[dict]:
	"""The layer a user's save stores, when their editor showed them only the items in `seen`.

	`below`, `below_hidden` and `sent` are what `reduce_arrangement` takes: the sidebar under their
	layer as their editor showed it, and what they sent. `base` is the whole sidebar unfiltered,
	`levels` the layers under theirs and `stored` their layer as it stands.
	"""
	layer = reduce_arrangement(below, below_hidden, sent)
	shown, shown_hidden = arranged_by(below, below_hidden, [as_sent(row) for row in sent])
	visible = seen | {item_key(item) for item in shown}
	now, now_hidden = resolve_rows(base, [*levels, stored])
	unseen = {item_key(item) for item in now if item_key(item) not in visible}
	if not unseen:
		return layer

	whole, whole_hidden = resolve_rows(base, levels)
	desired = with_unseen(shown, now, visible)
	hidden = {**shown_hidden, **{key: now_hidden.get(key, False) for key in unseen}}
	placed = nest(resolve_rows(whole, [layer])[0])
	own = {item_key(row) for row in stored if row.get("added")}
	by_key = {item_key(item): item for item in whole}

	for item in [entry for entry in desired if item_key(entry) in unseen]:
		key = item_key(item)
		where = sibling_place(key, desired)
		anchors = anchors_for_place(where, visible)
		if key in own:
			layer.append(own_row(as_sent({**item, "hidden": int(hidden[key])}), anchors))
			hold(placed, item, anchors)
			continue

		moves = sibling_place(key, placed)[:2] != where[:2]
		if row := delta_row(item, by_key[key], hidden, whole_hidden, anchors if moves else None):
			layer.append(row)
		if moves:
			hold(placed, item, anchors)

	return layer


def with_unseen(shown: list[dict], now: list[dict], visible: set[str]) -> list[dict]:
	"""`shown`, nested, with each item of `now` it lacks put back after the sibling it follows in
	`now`, or before the one it precedes, in the same section."""
	desired = nest([dict(item) for item in shown])
	nested = nest([dict(item) for item in now])
	order = siblings(nested)

	for item in nested:
		key = item_key(item)
		if key in visible:
			continue

		parent = item.get("parent_key")
		keys = order[parent]
		index = keys.index(key)
		there = {item_key(entry) for entry in desired if entry.get("parent_key") == parent}
		after = next((other for other in reversed(keys[:index]) if other in there), None)
		before = None if after else next((other for other in keys[index + 1 :] if other in there), None)

		desired.append(item)
		if after or before or parent:
			place(desired, item, {"after": after, "before": before, "parent_key": parent}, key=item_key)

	return desired


def hold(placed: list[dict], item: dict, anchors: list[dict]) -> None:
	"""Apply one more row to `placed`, a nested list, as boot applies it after the rows before it."""
	present = {item_key(entry): entry for entry in placed}
	entry = present.get(item_key(item))
	if entry is None:
		entry = {**item, "parent_key": None}
		placed.append(entry)
		present[item_key(entry)] = entry

	place_by_anchors(
		placed,
		[(entry, anchor_attempts(anchors))],
		key=item_key,
		target_key=lambda target, name, field: section_target(target, name, field, present),
	)


def sibling_place(key: str, items: list[dict]) -> Place:
	"""Where `key` sits in `items`, a nested list."""
	for parent, keys in siblings(items).items():
		if key in keys:
			index = keys.index(key)
			return parent, keys[index - 1] if index else None, keys[index + 1 :]

	return None, None, []


def anchors_for_place(where: Place, visible: set[str]) -> list[dict]:
	"""Anchors that hold an item at `where`: after the sibling before it, else before the first
	visible sibling after it, else in its section.

	Not before an unseen sibling: its row, if it gets one, is placed after this one, so the anchor
	would name where that sibling was before it moved.
	"""
	parent, after, later = where
	attempts = [{"after": after}] if after else []
	if before := next((other for other in later if other in visible), None):
		attempts.append({"before": before})
	if parent:
		attempts.append({"parent_key": parent})
	return attempts
