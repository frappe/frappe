# Copyright (c) 2026, Frappe Technologies and Contributors
# License: MIT. See LICENSE

"""The read and save an app that draws its own sidebar calls, such as CRM's."""

from unittest.mock import patch

import frappe
from frappe.desk.doctype.custom_sidebar import custom_sidebar
from frappe.desk.doctype.custom_sidebar.custom_sidebar import (
	CustomSidebar,
	get_resolved_sidebar_items,
	get_sidebar_layer,
	save_sidebar_customization,
	save_sidebar_layer,
	save_site_sidebar,
)
from frappe.desk.doctype.custom_sidebar.test_custom_sidebar import make_user
from frappe.desk.doctype.custom_sidebar.test_sidebar_layers import (
	MODULE,
	OTHER,
	USER,
	SidebarLayersTestCase,
	key,
	row,
)
from frappe.desk.doctype.sidebar.test_sidebar import system_write

SIDEBAR = "Test Own Sidebar"
SECTION_KEY = "follow_ups"


def section(label: str, key: str) -> dict:
	return {"type": "Section Break", "label": label, "key": key}


def labels(items: list[dict]) -> list[str]:
	return [item["label"] for item in items]


class OutsideDeskTestCase(SidebarLayersTestCase):
	def setUp(self):
		super().setUp()
		self.ship_outside_desk(
			[
				row("ToDo"),
				row("Role"),
				section("Follow-ups", SECTION_KEY),
				row("Note", child=1),
				row("Event", child=1),
			]
		)
		self.viewer = make_user(OTHER, ["Desk User"]).name
		self.addCleanup(frappe.delete_doc, "User", self.viewer, force=True, ignore_missing=True)

	def ship_outside_desk(self, rows: list[dict]) -> None:
		"""A sidebar its app draws outside desk, with no module, as CRM ships "Frappe CRM"."""
		doc = (
			frappe.get_doc("Sidebar", SIDEBAR)
			if frappe.db.exists("Sidebar", SIDEBAR)
			else frappe.new_doc("Sidebar")
		)
		doc.update({"title": SIDEBAR, "module": None, "app": "frappe", "not_a_desk_shell": 1})
		doc.set("items", rows)
		with system_write():
			doc.save(ignore_permissions=True)
		self.addCleanup(frappe.delete_doc, "Sidebar", SIDEBAR, force=True, ignore_missing=True)
		frappe.clear_cache(doctype="Sidebar")

	def save(self, layer: str, items: list[dict], **stamps) -> dict:
		return save_sidebar_layer(SIDEBAR, layer, items, **stamps)

	def hide(self, layer: str, hidden_key: str) -> dict:
		"""Hide one row the way an editor does: the whole arrangement sent back, that row flagged."""
		items = get_sidebar_layer(layer, sidebar=SIDEBAR)["items"]
		return self.save(layer, [{**item, "hidden": int(item["key"] == hidden_key)} for item in items])


class TestTheResolvedRead(OutsideDeskTestCase):
	def test_it_is_the_shipped_sidebar_with_no_layer(self):
		self.assertEqual(
			labels(get_resolved_sidebar_items(SIDEBAR)), ["ToDo", "Role", "Follow-ups", "Note", "Event"]
		)

	def test_both_layers_apply(self):
		self.save("site", [row("ToDo", label="Tasks"), row("Role")])
		frappe.set_user(USER)
		self.save("user", [{"key": key("Role")}, {"key": key("ToDo")}])

		self.assertEqual(labels(get_resolved_sidebar_items(SIDEBAR))[:2], ["Role", "Tasks"])

	def test_rows_the_user_cannot_read_are_left_out(self):
		frappe.set_user(self.viewer)
		self.assertEqual(labels(get_resolved_sidebar_items(SIDEBAR)), ["ToDo", "Follow-ups", "Note", "Event"])

	def test_a_hidden_row_is_left_out(self):
		self.hide("site", key("Note"))
		items = get_resolved_sidebar_items(SIDEBAR)

		self.assertNotIn("Note", labels(items))
		self.assertFalse(any("hidden" in item for item in items))

	def test_a_hidden_section_takes_its_rows_with_it(self):
		self.hide("site", SECTION_KEY)
		self.assertEqual(labels(get_resolved_sidebar_items(SIDEBAR)), ["ToDo", "Role"])

	def test_a_section_the_user_hides_takes_its_rows_only_for_them(self):
		frappe.set_user(USER)
		self.hide("user", SECTION_KEY)
		self.assertEqual(labels(get_resolved_sidebar_items(SIDEBAR)), ["ToDo", "Role"])

		frappe.set_user(self.viewer)
		self.assertEqual(labels(get_resolved_sidebar_items(SIDEBAR)), ["ToDo", "Follow-ups", "Note", "Event"])

	def test_a_row_moved_out_of_a_hidden_section_stays(self):
		self.save(
			"site",
			[
				row("ToDo"),
				row("Event"),
				row("Role"),
				{"key": SECTION_KEY, "hidden": 1},
				{"key": key("Note"), "child": 1},
			],
		)
		self.assertEqual(labels(get_resolved_sidebar_items(SIDEBAR)), ["ToDo", "Event", "Role"])

	def test_a_row_above_every_section_is_in_none(self):
		self.ship_outside_desk(
			[row("Event", child=1), row("ToDo"), section("Follow-ups", SECTION_KEY), row("Note", child=1)]
		)
		self.hide("site", SECTION_KEY)
		self.assertEqual(labels(get_resolved_sidebar_items(SIDEBAR)), ["Event", "ToDo"])

	def test_one_users_layer_stays_out_of_anothers_read(self):
		frappe.set_user(USER)
		self.save("user", [{"key": key("Event")}, {"key": key("ToDo"), "hidden": 1}])
		self.assertEqual(labels(get_resolved_sidebar_items(SIDEBAR))[:2], ["Event", "Role"])

		frappe.set_user(self.viewer)
		self.assertEqual(labels(get_resolved_sidebar_items(SIDEBAR)), ["ToDo", "Follow-ups", "Note", "Event"])

	def test_the_editor_still_sees_what_is_hidden(self):
		self.hide("site", SECTION_KEY)
		items = get_sidebar_layer("site", sidebar=SIDEBAR)["items"]
		self.assertEqual(len(items), 5)

	def test_a_row_the_site_added_that_the_user_cannot_read_is_left_out(self):
		added = {
			"added": 1,
			"type": "Link",
			"link_type": "DocType",
			"link_to": "Error Log",
			"label": "Errors",
		}
		self.save("site", [added])
		self.assertIn("Errors", labels(get_resolved_sidebar_items(SIDEBAR)))

		frappe.set_user(self.viewer)
		self.assertNotIn("Errors", labels(get_resolved_sidebar_items(SIDEBAR)))


class TestTheSave(OutsideDeskTestCase):
	def test_it_returns_the_layer_as_the_editor_reads_it(self):
		frappe.set_user(USER)
		state = self.save("user", [row("Role"), row("ToDo")])

		self.assertEqual(state, get_sidebar_layer("user", sidebar=SIDEBAR))
		self.assertEqual(labels(state["items"])[:2], ["Role", "ToDo"])
		self.assertTrue(state["modified"])

	def test_a_site_save_returns_the_site_layer(self):
		state = self.save("site", [row("Role"), row("ToDo")])
		self.assertEqual(state, get_sidebar_layer("site", sidebar=SIDEBAR))
		self.assertNotIn("site_modified", state)

	def test_it_does_not_build_the_desk_payload(self):
		with patch.object(custom_sidebar, "module_payload", side_effect=AssertionError("desk payload")):
			self.save("site", [row("Role")])
			frappe.set_user(USER)
			self.save("user", [row("Event")])

	def test_only_a_site_editor_saves_the_site_layer(self):
		frappe.set_user(self.viewer)
		with self.assertRaises(frappe.PermissionError):
			self.save("site", [row("Role")])

	def test_a_guest_has_no_layer_to_save(self):
		frappe.set_user("Guest")
		with self.assertRaises(frappe.PermissionError):
			self.save("user", [row("Role")])
		self.assertFalse(frappe.db.exists("Custom Sidebar", {"sidebar": SIDEBAR, "user": "Guest"}))

	def test_a_stale_save_is_refused(self):
		frappe.set_user(USER)
		opened = get_sidebar_layer("user", sidebar=SIDEBAR)
		self.save("user", [row("Role")], modified=opened["modified"])

		with self.assertRaises(frappe.TimestampMismatchError):
			self.save("user", [row("Event")], modified=opened["modified"])

	def test_a_user_save_over_a_site_change_is_refused(self):
		frappe.set_user(USER)
		opened = get_sidebar_layer("user", sidebar=SIDEBAR)
		frappe.set_user("Administrator")
		self.save("site", [{"key": key("Role"), "hidden": 1}])

		frappe.set_user(USER)
		with self.assertRaises(frappe.TimestampMismatchError):
			self.save(
				"user", opened["items"], modified=opened["modified"], site_modified=opened["site_modified"]
			)

	def test_two_rows_for_one_item_are_refused(self):
		"""With the desk save's message and title, before any `validate` hook runs: apps that
		draw their own sidebar assert both."""
		note = {"added": 1, "type": "Link", "link_type": "DocType", "link_to": "Note", "label": "Notes"}
		validated = []
		for layer in ("site", "user"):
			frappe.set_user("Administrator" if layer == "site" else USER)
			frappe.clear_messages()
			# `validate` hooks run after the controller's own, so a controller never reached means
			# no hook was either.
			with (
				patch.object(CustomSidebar, "validate", lambda doc: validated.append(doc.user)),
				self.assertRaises(frappe.ValidationError) as refused,
			):
				self.save(layer, [note, {**note, "label": "Notes again"}])

			self.assertNotIsInstance(refused.exception, frappe.TimestampMismatchError)
			self.assertEqual(
				str(refused.exception),
				"<strong>Notes</strong> is on this sidebar more than once. Remove one of them and save again.",
			)
			self.assertEqual(frappe.get_message_log()[-1]["title"], "Item Already on the Sidebar")
			self.assertEqual(validated, [], "refused before any validate hook")

		frappe.set_user("Administrator")
		with patch.object(CustomSidebar, "validate", lambda doc: validated.append(doc.user)):
			self.save("site", [note])
		self.assertEqual(validated, [""], "sanity: a save that is not refused reaches validate")

	def test_a_header_only_save_leaves_the_rows(self):
		self.save("site", [row("Role"), row("ToDo")])
		state = save_sidebar_layer(SIDEBAR, "site", None, label="Mine")

		self.assertEqual(labels(state["items"])[:2], ["Role", "ToDo"])
		self.assertEqual(
			frappe.db.get_value("Custom Sidebar", {"sidebar": SIDEBAR, "user": ""}, "label"), "Mine"
		)


class TestTheDeskEndpointsKeepTheirShape(SidebarLayersTestCase):
	def test_they_still_return_the_module_payload(self):
		self.ship(MODULE, ["ToDo", "Note"])
		site = save_site_sidebar(sidebar=MODULE, items=[row("Note"), row("ToDo")])
		frappe.set_user(USER)
		mine = save_sidebar_customization(sidebar=MODULE, items=[row("ToDo"), row("Note")])

		for payload in (site, mine):
			self.assertEqual(set(payload), {"module_sidebars", "entity_module"})
