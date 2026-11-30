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
	flatten,
	nest,
	own_row,
	reduce_arrangement,
	resolve_rows,
	siblings,
)
from frappe.desk.doctype.sidebar.sidebar import item_key
from frappe.desk.layers import place

# A resolved list and its hidden map, as `resolve_rows` returns them.
Resolved = tuple[list[dict], dict[str, bool]]


def reduce_for_viewer(
	below: list[dict],
	below_hidden: dict[str, bool],
	sent: list[dict],
	seen: set[str],
	whole: Resolved,
	current: Resolved,
) -> list[dict]:
	"""The layer a user's save stores, when their editor showed them only the items in `seen`.

	`below`, `below_hidden` and `sent` are what `reduce_arrangement` takes: the sidebar under their
	layer as their editor showed it, and what they sent. `whole` is the sidebar under their layer
	with nothing filtered out, and `current` their stored layer over it.
	"""
	layer = reduce_arrangement(below, below_hidden, sent)
	shown, shown_hidden = arranged_by(below, below_hidden, [as_sent(row) for row in sent])
	skip = seen | {item_key(item) for item in shown}
	now, now_hidden = current
	unseen = [item for item in now if item_key(item) not in skip]
	if not unseen:
		return layer

	desired = with_unseen(shown, now, skip)
	hidden = {**shown_hidden, **{item_key(item): now_hidden.get(item_key(item), False) for item in unseen}}
	whole_items, whole_hidden = whole
	by_key = {item_key(item): item for item in whole_items}
	resolved = None
	for item in [entry for entry in desired if item_key(entry) not in skip]:
		key = item_key(item)
		place_now = sibling_place(key, desired)
		anchors = anchors_for_place(place_now, skip)
		if item.get("added"):
			layer.append(own_row(as_sent({**item, "hidden": int(hidden[key])}), anchors))
			resolved = None
			continue

		resolved = resolved or resolve_rows(whole_items, [layer])[0]
		lands = sibling_place(key, resolved)[:2] == place_now[:2]
		if row := delta_row(item, by_key[key], hidden, whole_hidden, None if lands else anchors):
			layer.append(row)
			resolved = None

	return layer


def with_unseen(shown: list[dict], now: list[dict], skip: set[str]) -> list[dict]:
	"""`shown` with each item of `now` it lacks put back after the sibling it follows in `now`, or
	before the one it precedes, in the same section."""
	desired = nest([dict(item) for item in shown])
	nested = nest([dict(item) for item in now])
	order = siblings(nested)

	for item in nested:
		key = item_key(item)
		if key in skip:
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

	return flatten(desired)


def sibling_place(key: str, items: list[dict]) -> tuple[str | None, str | None, list[str]]:
	"""Where `key` sits in `items`: its section, the sibling before it and the siblings after it."""
	for parent, keys in siblings(nest([dict(item) for item in items])).items():
		if key in keys:
			index = keys.index(key)
			return parent, keys[index - 1] if index else None, keys[index + 1 :]

	return None, None, []


def anchors_for_place(where: tuple[str | None, str | None, list[str]], seen: set[str]) -> list[dict]:
	"""Anchors that hold an item at `where`: after the sibling before it, else before the first one
	after it that is `seen`, else in its section.

	Rows are placed in order and this item's are placed before those of the unseen items after it,
	so an anchor before one of those would name where it sits before it moves.
	"""
	parent, after, later = where
	attempts = [{"after": after}] if after else []
	if before := next((other for other in later if other in seen), None):
		attempts.append({"before": before})
	if parent:
		attempts.append({"parent_key": parent})
	return attempts
