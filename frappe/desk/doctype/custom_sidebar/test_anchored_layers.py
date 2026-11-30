# Copyright (c) 2026, Frappe Technologies and Contributors
# License: MIT. See LICENSE

"""The anchored merge on its own: what a save stores and how it resolves, over plain lists.

A sidebar here is written as a list of names, where `#Name` is a section and `  Name` is a member
of the section above it. That is how the desk draws one, which is what these tests are about.
"""

import json
import random

import frappe
from frappe.desk.doctype.custom_sidebar.arrangement import (
	anchors_for,
	flatten,
	nest,
	reduce_arrangement,
	resolve_rows,
)
from frappe.desk.doctype.sidebar.sidebar import item_key, unlinked_key
from frappe.desk.layers import anchor_attempts, place_by_anchors
from frappe.tests import IntegrationTestCase


def item(spec: str) -> dict:
	"""One entry in the boot payload's shape, from `Name`, `  Name` or `#Name`."""
	name = spec.strip()
	if name.startswith("#"):
		label = name[1:]
		return {
			"type": "Section Break",
			"label": label,
			"child": 0,
			"key": unlinked_key({"type": "Section Break", "label": label}),
		}

	return {
		"type": "Link",
		"link_type": "DocType",
		"link_to": name,
		"label": name,
		"child": int(spec.startswith(" ")),
		"key": f"Link|DocType|{name}||",
	}


def sidebar(*specs: str) -> list[dict]:
	return [item(spec) for spec in specs]


def drawn(items: list[dict]) -> list[str]:
	"""A resolved list written back in the notation, so a failure reads as a sidebar."""
	return [
		f"#{entry['label']}"
		if entry["type"] == "Section Break"
		else ("  " if entry["child"] else "") + entry["link_to"]
		for entry in items
	]


def save(below: list[dict], sent: list[dict], below_layers: list | None = None) -> list[frappe._dict]:
	"""What a save stores over `below` (and the layers already on it), as stored rows."""
	resolved, hidden = resolve_rows(below, below_layers or [])
	return [frappe._dict(row) for row in reduce_arrangement(resolved, hidden, [dict(row) for row in sent])]


def shown(base: list[dict], *layers: list) -> list[str]:
	resolved, hidden = resolve_rows(base, list(layers))
	return [
		name for entry, name in zip(resolved, drawn(resolved), strict=True) if not hidden.get(item_key(entry))
	]


class TestWhatASaveStores(IntegrationTestCase):
	def test_an_untouched_arrangement_stores_nothing(self):
		base = sidebar("A", "B", "#S", "  C")
		self.assertEqual(save(base, base), [])

	def test_one_move_is_one_row(self):
		"""The whole point: one change, one row. Everything else follows the layer below."""
		base = sidebar("A", "B", "C", "D", "E")
		rows = save(base, sidebar("A", "D", "B", "C", "E"))

		self.assertEqual([row.link_to for row in rows], ["D"])
		self.assertEqual(
			json.loads(rows[0].anchors), [{"after": item("A")["key"]}, {"before": item("B")["key"]}]
		)

	def test_a_relabel_stores_the_field_and_nothing_else(self):
		base = sidebar("A", "B")
		sent = sidebar("A", "B")
		sent[1]["label"] = "Bee"
		rows = save(base, sent)

		self.assertEqual(len(rows), 1)
		self.assertEqual(
			(rows[0].link_to, json.loads(rows[0].overrides), rows[0].label), ("B", ["label"], "Bee")
		)
		self.assertEqual(json.loads(rows[0].anchors), [])

	def test_a_partial_list_still_means_the_old_rule(self):
		"""An API caller sending only some rows meant "these first", and still does."""
		base = sidebar("A", "B", "C")
		rows = save(base, [{"key": item("C")["key"]}])

		self.assertEqual(shown(base, rows), ["C", "A", "B"])

	def test_rows_that_are_all_additions_go_at_the_end(self):
		base = sidebar("A", "B")
		added = {"added": 1, "type": "Link", "link_type": "DocType", "link_to": "N", "label": "N"}
		rows = save(base, [added])

		self.assertEqual(shown(base, rows), ["A", "B", "N"])


class TestNewItemsLandWhereTheAppPutsThem(IntegrationTestCase):
	"""The acceptance test, over lists: someone rearranges, and the app ships more later."""

	def test_a_new_item_lands_at_its_shipped_position(self):
		base = sidebar("Home", "Dashboard", "Leads", "Contacts", "Notes")
		rows = save(base, sidebar("Home", "Dashboard", "Contacts", "Leads", "Notes"))

		later = sidebar("Home", "Dashboard", "Leads", "Contacts", "Deals", "Notes")
		self.assertEqual(shown(later, rows), ["Home", "Dashboard", "Contacts", "Leads", "Deals", "Notes"])

	def test_a_new_item_in_a_section_the_user_moved_travels_with_it(self):
		base = sidebar("A", "#Reports", "  R1", "  R2", "B")
		rows = save(base, sidebar("#Reports", "  R1", "  R2", "A", "B"))

		later = sidebar("A", "#Reports", "  R1", "  R2", "  R3", "B")
		self.assertEqual(shown(later, rows), ["#Reports", "  R1", "  R2", "  R3", "A", "B"])

	def test_a_new_item_lands_outside_a_section_when_the_app_puts_it_there(self):
		"""The proposal's picture: the user moved Payment Entry up, the app adds Budget Variance."""
		base = sidebar("Sales Invoice", "Purchase Invoice", "Payment Entry", "#Reports", "  GL", "  TB")
		rows = save(
			base, sidebar("Payment Entry", "Sales Invoice", "Purchase Invoice", "#Reports", "  GL", "  TB")
		)

		later = sidebar(
			"Sales Invoice", "Purchase Invoice", "Payment Entry", "Budget", "#Reports", "  GL", "  TB"
		)
		self.assertEqual(
			shown(later, rows),
			["Payment Entry", "Sales Invoice", "Purchase Invoice", "Budget", "#Reports", "  GL", "  TB"],
		)

	def test_an_old_layer_still_puts_new_items_last(self):
		"""A layer stored as a whole arrangement resolves as it always did, so nothing changes on
		upgrade until it is saved again."""
		old = [
			frappe._dict(type="Link", link_type="DocType", link_to=name, child=0) for name in ("C", "A", "B")
		]

		later = sidebar("A", "N", "B", "C")
		self.assertEqual(shown(later, old), ["C", "A", "B", "N"])


class TestSectionMembershipTravelsWithMoves(IntegrationTestCase):
	"""Once a layer stores only its changes, which section an item is in has to travel with the
	move, since nothing restates it on every row any more."""

	def test_moving_a_section_carries_its_members(self):
		base = sidebar("A", "#S", "  B", "  C", "#T", "  D")
		rows = save(base, sidebar("#T", "  D", "A", "#S", "  B", "  C"))

		self.assertEqual([row.key for row in rows], [item("#T")["key"]])
		self.assertEqual(shown(base, rows), ["#T", "  D", "A", "#S", "  B", "  C"])

	def test_an_item_moves_into_a_section(self):
		base = sidebar("A", "B", "#S", "  C")
		rows = save(base, sidebar("A", "#S", "  C", "  B"))

		self.assertEqual(shown(base, rows), ["A", "#S", "  C", "  B"])

	def test_an_item_leaves_a_section_without_changing_place(self):
		"""The half a `child` override could not say: same position, no longer a member."""
		base = sidebar("A", "#S", "  B", "  C")
		rows = save(base, sidebar("A", "#S", "  B", "C"))

		self.assertEqual(shown(base, rows), ["A", "#S", "  B", "C"])
		self.assertEqual([row.link_to for row in rows], ["C"])

	def test_an_item_moves_from_one_section_to_another(self):
		base = sidebar("#S", "  A", "  B", "#T", "  C")
		rows = save(base, sidebar("#S", "  A", "#T", "  B", "  C"))

		self.assertEqual(shown(base, rows), ["#S", "  A", "#T", "  B", "  C"])

	def test_an_item_moved_into_a_section_stays_there_when_its_neighbours_go(self):
		"""A move falls back to the next row that stayed, then to the end of its section, so
		membership survives the app removing the rows it was anchored to."""
		base = sidebar("A", "#S", "  B", "  C")
		rows = save(base, sidebar("#S", "  B", "  A", "  C"))

		self.assertEqual(shown(sidebar("A", "#S", "  C"), rows), ["#S", "  A", "  C"])
		self.assertEqual(shown(sidebar("A", "#S", "  D"), rows), ["#S", "  D", "  A"])

	def test_a_new_section_takes_existing_items(self):
		base = sidebar("A", "B", "C")
		new = {"added": 1, "type": "Section Break", "label": "Mine"}
		sent = [dict(item("A")), new, {**item("B"), "child": 1}, {**item("C"), "child": 1}]
		rows = save(base, sent)

		self.assertEqual(shown(base, rows), ["A", "#Mine", "  B", "  C"])

	def test_a_user_move_inside_a_section_the_site_moved(self):
		"""Two layers, each storing only its own change, compose."""
		base = sidebar("A", "#S", "  B", "  C", "D")
		site = save(base, sidebar("#S", "  B", "  C", "A", "D"))
		user = save(base, sidebar("#S", "  C", "  B", "A", "D"), below_layers=[site])

		self.assertEqual(shown(base, site, user), ["#S", "  C", "  B", "A", "D"])

	def test_a_section_never_lands_inside_another(self):
		"""The desk draws one level. A section anchored beside a row that has since moved into a
		section goes beside that section instead, and one anchored into a section is refused."""
		base = sidebar("#S", "  A", "#T", "  B", "  C")

		def section_row(*anchors):
			return frappe._dict(
				type="Section Break", key=item("#S")["key"], overrides="[]", anchors=json.dumps(list(anchors))
			)

		beside = section_row({"after": item("B")["key"]})
		self.assertEqual(shown(base, [beside]), ["#T", "  B", "  C", "#S", "  A"])

		into = section_row({"parent_key": item("#T")["key"]})
		self.assertEqual(shown(base, [into]), drawn(base))

	def test_an_added_row_the_app_later_ships_too_keeps_its_section(self):
		"""A site added a link in a section, then the app shipped the same link there. The added
		row stands in for the shipped one, in the same section."""
		base = sidebar("A", "#S", "  B")
		added = {"added": 1, "type": "Link", "link_type": "DocType", "link_to": "N", "label": "N", "child": 1}
		rows = save(base, [*sidebar("A", "#S", "  B"), added])

		later = sidebar("A", "#S", "  B", "  N")
		self.assertEqual(shown(later, rows), ["A", "#S", "  B", "  N"])
		self.assertEqual(shown(later, save(later, [*later[:3], added])), ["A", "#S", "  B", "  N"])

	def test_hiding_a_section_keeps_its_members_with_it(self):
		base = sidebar("A", "#S", "  B")
		sent = sidebar("A", "#S", "  B")
		sent[1]["hidden"] = 1
		rows = save(base, sent)

		resolved, hidden = resolve_rows(base, [rows])
		self.assertTrue(hidden[item("#S")["key"]])
		self.assertEqual(drawn(resolved), ["A", "#S", "  B"])


class TestOverridesSayOnlyWhatTheyChange(IntegrationTestCase):
	def test_a_checkbox_can_be_overridden_both_ways(self):
		"""The proposal's table: the site closes a section, Priya opens it, Ravi only renames it
		and so still sees it closed."""
		base = sidebar("#Reports", "  GL")
		base[0]["keep_closed"] = 0

		closed = sidebar("#Reports", "  GL")
		closed[0]["keep_closed"] = 1
		site = save(base, closed)

		opened = sidebar("#Reports", "  GL")
		opened[0]["keep_closed"] = 0
		priya = save(base, opened, below_layers=[site])

		renamed = [{"key": item("#Reports")["key"], "label": "My reports"}, item("  GL")]
		ravi = save(base, renamed, below_layers=[site])

		def section(*layers):
			return resolve_rows(base, list(layers))[0][0]

		self.assertEqual(section(site)["keep_closed"], 1)
		self.assertEqual(section(site, priya)["keep_closed"], 0)
		self.assertEqual(
			(section(site, ravi)["keep_closed"], section(site, ravi)["label"]), (1, "My reports")
		)
		self.assertEqual(json.loads(ravi[0].overrides), ["label"])

	def test_a_field_not_sent_is_no_opinion(self):
		base = sidebar("#S", "  A")
		base[0]["collapsible"] = 1

		rows = save(base, [{"key": item("#S")["key"], "hidden": 0}, item("  A")])
		self.assertEqual(rows, [])

	def test_a_relabel_does_not_keep_an_item_the_site_later_hides(self):
		"""Hiding is an override like any other, so a row that only renamed has no say in it."""
		base = sidebar("A", "B")
		renamed = sidebar("A", "B")
		renamed[1]["label"] = "Bee"
		user = save(base, renamed)

		hiding = sidebar("A", "B")
		hiding[1]["hidden"] = 1
		site = save(base, hiding)

		self.assertEqual(shown(base, site, user), ["A"])

	def test_a_user_can_bring_back_what_the_site_hid(self):
		base = sidebar("A", "B")
		hiding = sidebar("A", "B")
		hiding[1]["hidden"] = 1
		site = save(base, hiding)

		back = sidebar("A", "B")
		user = save(base, back, below_layers=[site])

		self.assertEqual(json.loads(user[0].overrides), ["hidden"])
		self.assertEqual(shown(base, site, user), ["A", "B"])


class TestTheRoundTrip(IntegrationTestCase):
	"""Whatever a client sends, resolving what was stored gives back what it sent."""

	def random_sidebar(self, rng: random.Random, names: list[str], sections: int) -> list[dict]:
		pool = list(names)
		rng.shuffle(pool)
		headers = [f"#S{n}" for n in range(sections)]
		members: dict[str, list[str]] = {header: [] for header in headers}
		top = list(headers)
		for name in pool:
			if headers and rng.random() < 0.6:
				members[rng.choice(headers)].append(f"  {name}")
			else:
				top.append(name)
		rng.shuffle(top)
		return sidebar(*[spec for entry in top for spec in [entry, *members.get(entry, [])]])

	def test_any_rearrangement_survives_the_reduction(self):
		for seed in range(300):
			rng = random.Random(seed)
			names = [f"D{n}" for n in range(rng.randint(1, 8))]
			sections = rng.randint(0, 3)
			base = self.random_sidebar(rng, names, sections)
			sent = self.random_sidebar(rng, names, sections)
			for entry in sent:
				entry["hidden"] = int(rng.random() < 0.15)

			rows = save(base, sent)
			resolved, hidden = resolve_rows(base, [rows])

			with self.subTest(seed=seed):
				self.assertEqual(drawn(resolved), drawn(sent))
				self.assertEqual(
					[bool(hidden.get(item_key(entry))) for entry in resolved],
					[bool(entry["hidden"]) for entry in sent],
				)


class TestPlacement(IntegrationTestCase):
	def test_malformed_anchors_are_no_anchors(self):
		self.assertEqual(anchor_attempts("not json"), [])
		self.assertEqual(anchor_attempts('{"after": "a"}'), [])
		self.assertEqual(anchor_attempts('[{"after": "a", "before": "b"}, 3, {}]'), [])
		self.assertEqual(
			anchor_attempts('[{"after": "a"}]'), [{"after": "a", "before": None, "parent_key": None}]
		)

	def test_an_anchor_that_leads_back_is_refused(self):
		items = [{"key": "a"}, {"key": "b"}]
		placed = [
			(items[0], [{"after": "b", "before": None, "parent_key": None}]),
			(items[1], [{"after": "a", "before": None, "parent_key": None}]),
		]
		result = place_by_anchors(
			items, placed, key=lambda entry: entry["key"], target_key=lambda _item, name, _field: name
		)
		self.assertEqual([entry["key"] for entry in result], ["b", "a"])

	def test_nest_and_flatten_follow_how_the_desk_draws(self):
		"""A member after an unrelated top-level row is still drawn in its section."""
		items = sidebar("#S", "  A", "B", "  C")
		self.assertEqual(drawn(flatten(nest(items))), ["#S", "  A", "  C", "B"])

	def test_anchors_name_only_rows_that_move(self):
		below = nest(sidebar("A", "B", "C"))
		desired = nest(sidebar("C", "A", "B"))
		self.assertEqual(list(anchors_for(below, desired)), [item("C")["key"]])
