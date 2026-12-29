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
from frappe.desk.doctype.custom_sidebar.unseen import reduce_for_viewer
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


def viewer(*unseen: str):
	"""Who a user is, for a merge: an item they cannot see by permission, by name."""
	names = set(unseen)
	return lambda entry: bool(entry.get("added")) or entry.get("link_to") not in names


def seen_by(base: list[dict], layers: list, visible, keep_hidden: bool = False) -> list[dict]:
	"""What `visible`'s user is shown: the layers merged over the whole sidebar, then filtered, as
	`resolve_for_viewer` does at boot and in the editor."""
	resolved, hidden = resolve_rows(base, layers, visible)
	return [
		{**entry, "hidden": int(bool(hidden.get(item_key(entry))))}
		for entry in resolved
		if visible(entry) and (keep_hidden or not hidden.get(item_key(entry)))
	]


def names(items: list[dict]) -> list[str]:
	return [f"#{entry['label']}" if entry["type"] == "Section Break" else entry["link_to"] for entry in items]


class TestAUserWhoCannotSeeEverything(IntegrationTestCase):
	"""A site layer is arranged by an editor who sees the whole sidebar, and applied for users who
	see part of it. Its anchors may name rows a user cannot see, so the merge runs over the whole
	sidebar and the permission filter runs after it."""

	def test_an_old_site_layer_saved_again_looks_the_same_to_them(self):
		"""The upgrade check's repro: an old layer that reversed everything, re-saved."""
		base = sidebar("Home", "Dashboard", "A", "#S1", "  c1", "  c2", "#S2", "  d1", "  d2")
		old = [frappe._dict(entry, added=0, hidden=0) for entry in reversed(base)]
		for row in old:
			row.label = f"Old {row.label}" if row.type == "Section Break" else None

		editor_view, hidden = resolve_rows(base, [old])
		resaved = [frappe._dict(row) for row in reduce_arrangement(base, hidden, editor_view)]
		user = viewer("Dashboard", "A", "c1")

		before = names(seen_by(base, [old], user))
		self.assertEqual(before, ["d2", "d1", "#Old S2", "c2", "#Old S1", "Home"])
		self.assertEqual(names(seen_by(base, [resaved], user)), before)

	def test_an_old_site_layer_that_moved_whole_sections_saved_again_looks_the_same_to_them(self):
		"""The editor's block reorder, as the upgrade check found it on ERPNext's Selling sidebar:
		whole sections moved between the links with their members, members reordered inside them,
		and a user who cannot open one of the members."""
		base = sidebar(
			"Home",
			"Dashboard",
			"Customer",
			"Sales Order",
			"#Reports",
			"  Analytics",
			"  Register",
			"  Profit",
			"#Items",
			"  Item",
			"  Price",
			"  Rule",
			"#Setup",
			"  Group",
			"  Territory",
		)
		blocks = [
			"#Items",
			"  Rule",
			"  Item",
			"  Price",
			"#Reports",
			"  Profit",
			"  Analytics",
			"  Register",
		]
		old_specs = [
			"Sales Order",
			"Home",
			*blocks,
			"#Setup",
			"  Group",
			"  Territory",
			"Dashboard",
			"Customer",
		]
		old = [frappe._dict(item(spec), added=0, hidden=0) for spec in old_specs]

		editor_view, hidden = resolve_rows(base, [old])
		resaved = [frappe._dict(row) for row in reduce_arrangement(base, hidden, editor_view)]
		user = viewer("Item")

		before = drawn(seen_by(base, [old], user))
		self.assertEqual(before, [spec for spec in old_specs if spec.strip() != "Item"])
		self.assertEqual(drawn(seen_by(base, [resaved], user)), before)

		# Sanity: merging after the permission filter, as boot did before, gets this one wrong.
		filtered_first, _hidden = resolve_rows([entry for entry in base if user(entry)], [resaved])
		self.assertNotEqual(drawn(filtered_first), before)

	def test_a_site_move_next_to_a_row_they_cannot_see(self):
		base = sidebar("A", "B", "C", "D")
		site = save(base, sidebar("A", "C", "D", "B"))
		self.assertEqual(names(seen_by(base, [site], viewer("D"))), ["A", "C", "B"])

	def test_a_site_move_into_a_section_next_to_a_member_they_cannot_see(self):
		"""Membership comes from the anchor's target, which the user cannot see; it still holds."""
		base = sidebar("X", "#S", "  m1", "  m2")
		site = save(base, sidebar("#S", "  m1", "  X", "  m2"))

		self.assertEqual(drawn(seen_by(base, [site], viewer("m1", "m2"))), ["#S", "  X"])

	def test_a_move_next_to_a_section_the_site_hid(self):
		"""A hidden section is still in the merge, so a row anchored next to it lands there."""
		base = sidebar("A", "#S", "  m", "B")
		hid = sidebar("A", "#S", "  m", "B")
		hid[1]["hidden"] = 1
		site = save(base, hid)
		user_view = seen_by(base, [site], viewer(), keep_hidden=True)
		user = save(user_view, [user_view[0], user_view[3], user_view[1], user_view[2]])

		self.assertEqual(drawn(seen_by(base, [site, user], viewer())), ["A", "B", "  m"])

	def test_their_own_layer_over_a_site_layer_they_cannot_fully_see(self):
		base = sidebar("A", "B", "C", "#S", "  D", "  E")
		site = save(base, sidebar("#S", "  E", "  D", "C", "B", "A"))
		user = viewer("E", "B")

		mine = seen_by(base, [site], user, keep_hidden=True)
		self.assertEqual(names(mine), ["#S", "D", "C", "A"])
		desired = [mine[2], mine[0], mine[1], mine[3]]
		rows = [frappe._dict(row) for row in reduce_arrangement(mine, {}, desired)]

		self.assertEqual(drawn(seen_by(base, [site, rows], user)), ["C", "#S", "  D", "A"])

	def old_layer(self, *specs: str) -> list[frappe._dict]:
		"""A whole-arrangement layer, as one was stored before: every row it was shown, in order."""
		return [frappe._dict(item(spec), added=0, hidden=0) for spec in specs]

	def test_an_old_site_layer_under_their_own_anchored_layer(self):
		base = sidebar("A", "B", "C", "D")
		site = self.old_layer("D", "C", "B", "A")
		user = viewer("C")

		mine = seen_by(base, [site], user, keep_hidden=True)
		self.assertEqual(names(mine), ["D", "B", "A"])
		rows = [frappe._dict(row) for row in reduce_arrangement(mine, {}, [mine[2], mine[0], mine[1]])]

		self.assertEqual(names(seen_by(base, [site, rows], user)), ["A", "D", "B"])

	def test_their_own_old_layer_over_an_anchored_site_layer(self):
		"""Their old layer is read the way it always was, over what the site's layer leaves."""
		base = sidebar("A", "B", "C", "D")
		site = save(base, sidebar("D", "A", "B", "C"))
		mine = self.old_layer("B", "A")

		self.assertEqual(names(seen_by(base, [site, mine], viewer("C"))), ["B", "A", "D"])

	def test_an_added_row_after_rows_they_cannot_see_is_the_known_limit(self):
		"""Pinned, not wanted: an old site layer naming only rows this user cannot see, plus an
		added row, reads as appends for them and as an arrangement for the curator. One anchored
		layer cannot hold both, so after a re-save the added row sits where the curator put it."""
		base = sidebar("A", "B", "C")
		added = frappe._dict(type="Link", link_type="DocType", link_to="X", label="X", added=1, hidden=0)
		old = [frappe._dict(item("A"), added=0, hidden=0), added]
		user = viewer("A")

		self.assertEqual(names(seen_by(base, [old], user)), ["B", "C", "X"])

		curator, hidden = resolve_rows(base, [old])
		resaved = [frappe._dict(row) for row in reduce_arrangement(base, hidden, curator)]
		self.assertEqual(names(seen_by(base, [resaved], user)), ["X", "B", "C"])

	def test_any_arrangement_looks_right_to_any_viewer(self):
		"""The site arranges what it sees, a user arranges what they see over that, and each
		user is shown exactly what their own editor showed them."""
		helper = TestTheRoundTrip()
		for seed in range(300):
			rng = random.Random(seed)
			names_ = [f"D{n}" for n in range(rng.randint(1, 8))]
			sections = rng.randint(0, 3)
			base = helper.random_sidebar(rng, names_, sections)
			site_sent = helper.random_sidebar(rng, names_, sections)
			site = save(base, site_sent)
			user = viewer(*[name for name in names_ if rng.random() < 0.35])

			expected_site = [
				entry for entry in flatten(nest([dict(entry) for entry in site_sent])) if user(entry)
			]
			mine = seen_by(base, [site], user, keep_hidden=True)
			order = [entry["key"] for entry in mine]
			rng.shuffle(order)
			by_key = {entry["key"]: entry for entry in mine}
			desired = [dict(by_key[key], child=0) for key in order]
			rows = [frappe._dict(row) for row in reduce_arrangement(mine, {}, desired)]

			with self.subTest(seed=seed):
				self.assertEqual(names(seen_by(base, [site], user)), names(expected_site))
				self.assertEqual(names(seen_by(base, [site, rows], user)), names(flatten(nest(desired))))


class TestASaveKeepsWhatTheyCannotSeeNow(IntegrationTestCase):
	"""A user who lost access to an item saves an unrelated change, gets access back, and still sees
	what their layer did to it (`reduce_for_viewer`)."""

	def resave(
		self, base: list[dict], stored: list, user, change, below: list | None = None
	) -> list[frappe._dict]:
		"""What a user's save stores while `user` decides what their editor shows. `change` is what
		they do to that screen, and `below` the layers under theirs."""
		below = below or []
		view = seen_by(base, [*below, stored], user, keep_hidden=True)
		shown_below = seen_by(base, below, user, keep_hidden=True)
		rows = reduce_for_viewer(
			shown_below,
			{item_key(entry): bool(entry["hidden"]) for entry in shown_below},
			change(view),
			seen={item_key(entry) for entry in view},
			base=base,
			levels=below,
			stored=stored,
		)
		return [frappe._dict(row) for row in rows]

	def hide(self, name: str):
		return lambda view: [{**entry, "hidden": int(entry.get("link_to") == name)} for entry in view]

	def everything(self, base: list[dict], *layers: list) -> list[str]:
		"""What a user who can see the whole sidebar is shown, with labels."""
		entries = seen_by(base, list(layers), viewer())
		return [f"{name}={entry['label']}" for entry, name in zip(entries, drawn(entries), strict=True)]

	def test_a_move_relabel_and_hide_hold_when_access_returns(self):
		base = sidebar("ToDo", "Role", "Note", "Module", "Event")
		sent = sidebar("Role", "ToDo", "Note", "Module", "Event")
		sent[0]["label"], sent[3]["hidden"] = "Mine", 1
		stored = save(base, sent)
		before = self.everything(base, stored)
		self.assertEqual(before, ["Role=Mine", "ToDo=ToDo", "Note=Note", "Event=Event"])
		user = viewer("Role", "Module")

		resaved = self.resave(base, stored, user, self.hide("Note"))

		self.assertEqual(names(seen_by(base, [resaved], user)), ["ToDo", "Event"])
		self.assertEqual(self.everything(base, resaved), [name for name in before if name != "Note=Note"])

	def test_a_move_of_what_they_see_next_to_what_they_do_not(self):
		"""Their layer stored the move as the item they can still see going after the one they cannot,
		so keeping the rows about what they cannot see is not enough."""
		base = sidebar("A", "B", "C")
		stored = save(base, sidebar("B", "A", "C"))
		self.assertEqual([row.link_to for row in stored], ["A"], "sanity: A moved, not B")

		resaved = self.resave(base, stored, viewer("B"), self.hide("C"))

		self.assertEqual(self.everything(base, resaved), ["B=B", "A=A"])

	def test_an_old_layers_member_stays_in_its_section_and_place(self):
		base = sidebar("A", "B", "#S", "  m1", "  m2", "C")
		old = [
			frappe._dict(item(spec), added=0, hidden=0) for spec in ("#S", "  C", "  m2", "  m1", "A", "B")
		]
		old[1].label = "Mine"
		before = self.everything(base, old)
		self.assertEqual(before, ["#S=S", "  C=Mine", "  m2=m2", "  m1=m1", "A=A", "B=B"])

		resaved = self.resave(base, old, viewer("C"), self.hide("A"))

		self.assertEqual(self.everything(base, resaved), [name for name in before if name != "A=A"])
		self.assertTrue(all(row.anchors is not None for row in resaved))

	def test_an_added_row_they_cannot_open_is_kept_and_a_row_naming_nothing_is_not(self):
		base = sidebar("A", "B")
		added = {"type": "Link", "link_type": "DocType", "link_to": "X", "label": "X", "added": 1}
		gone = frappe._dict(item("Gone"), added=0, hidden=1, overrides='["hidden"]', anchors="[]")
		stored = [*save(base, [*sidebar("B"), added, *sidebar("A")]), gone]
		self.assertEqual(self.everything(base, stored), ["B=B", "X=X", "A=A"])

		resaved = self.resave(base, stored, lambda entry: entry.get("link_to") != "X", lambda view: view)

		self.assertEqual(self.everything(base, resaved), ["B=B", "X=X", "A=A"])
		self.assertNotIn("Gone", [row.link_to for row in resaved])

	def test_an_item_the_site_added_stays_the_sites(self):
		"""Not copied into their layer as an item of theirs, so the site's later changes to it still
		reach them."""
		base = sidebar("A", "B")
		added = {"type": "Link", "link_type": "DocType", "link_to": "X", "label": "X", "added": 1}
		site = save(base, [*sidebar("A", "B"), added])
		stored = save(base, sidebar("B", "A", "X"), [site])
		cannot_open_x = lambda entry: entry.get("link_to") != "X"  # noqa: E731

		resaved = self.resave(base, stored, cannot_open_x, self.hide("A"), [site])

		self.assertFalse([row for row in resaved if row.get("added")])
		relabelled = save(base, [*sidebar("A", "B"), {**added, "label": "Site X"}])
		self.assertEqual(self.everything(base, relabelled, resaved), ["B=B", "X=Site X"])

	def test_nothing_changes_for_any_arrangement_and_any_viewer(self):
		"""A user arranges the whole sidebar, over a site layer or not, in a layer stored either way,
		loses some of it, and saves what they are shown with one more item hidden. They see that
		change and no other, now and once access returns."""
		helper = TestTheRoundTrip()
		for seed in range(300):
			rng = random.Random(seed)
			names_ = [f"D{n}" for n in range(rng.randint(1, 8))]
			sections = rng.randint(0, 3)
			base = helper.random_sidebar(rng, names_, sections)
			below = [save(base, helper.random_sidebar(rng, names_, sections))] if rng.random() < 0.5 else []
			sent = helper.random_sidebar(rng, names_, sections)
			for entry in sent:
				entry["hidden"] = int(rng.random() < 0.2)
				if rng.random() < 0.2:
					entry["label"] = f"{entry['label']} mine"
			if rng.random() < 0.3:
				stored = [frappe._dict(entry, added=0) for entry in sent]
			else:
				stored = save(base, sent, below)
			user = viewer(*[name for name in names_ if rng.random() < 0.35])
			mine = seen_by(base, [*below, stored], user, keep_hidden=True)
			hide = rng.choice([entry["link_to"] for entry in mine if entry.get("link_to")] or [None])

			resaved = self.resave(base, stored, user, self.hide_one(hide), below)

			with self.subTest(seed=seed):
				self.assertEqual(
					self.everything(base, *below, resaved),
					[
						n
						for n in self.everything(base, *below, stored)
						if not n.strip().startswith(f"{hide}=")
					],
				)
				self.assertEqual(
					names(seen_by(base, [*below, resaved], user)),
					[n for n in names(seen_by(base, [*below, stored], user)) if n != hide],
				)

	def hide_one(self, name: str | None):
		return lambda view: [
			{**entry, "hidden": int(entry["hidden"] or (name is not None and entry.get("link_to") == name))}
			for entry in view
		]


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
