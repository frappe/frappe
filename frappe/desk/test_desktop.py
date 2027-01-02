# Copyright (c) 2015, Frappe Technologies Pvt. Ltd. and Contributors
# License: MIT. See LICENSE

import frappe
from frappe.desk.desktop import get_desktop_page
from frappe.tests import IntegrationTestCase


class TestDesktop(IntegrationTestCase):
	def test_get_desktop_page_accepts_native_dict(self):
		workspace = frappe.db.get_value("Workspace", {"public": 1}, "name")
		# page as a native dict instead of a JSON string (frappe.parse_json passthrough)
		result = get_desktop_page({"name": workspace})
		self.assertIsInstance(result, dict)
		self.assertIn("charts", result)


class TestWorkspaceWithMissingTargets(IntegrationTestCase):
	"""A workspace item whose target was deleted is skipped; the rest of its section still shows."""

	WORKSPACE = "Test Workspace With Missing Targets"
	MISSING = "Test Missing Workspace Target"
	USER = "test-missing-workspace-target@example.com"

	def setUp(self):
		frappe.get_doc(
			{
				"doctype": "User",
				"email": self.USER,
				"first_name": "Missing Target",
				"send_welcome_email": 0,
				"roles": [{"role": "System Manager"}],
			}
		).insert()

	def make_workspace(self, **sections):
		workspace = frappe.get_doc(
			{
				"doctype": "Workspace",
				"name": self.WORKSPACE,
				"label": self.WORKSPACE,
				"title": self.WORKSPACE,
				"module": "Core",
				"type": "Workspace",
				"public": 1,
				"hide_custom": 1,
				"content": "[]",
				**sections,
			}
		)
		# the target goes missing after the workspace is saved, e.g. when its app is uninstalled
		workspace.flags.ignore_links = True
		workspace.insert()

	def get_items(self, section):
		frappe.clear_messages()
		items = get_desktop_page({"name": self.WORKSPACE})[section]["items"]
		self.assertEqual(frappe.get_message_log(), [])
		return items

	def test_link_to_missing_doctype_keeps_the_other_links(self):
		self.make_workspace(
			links=[
				{"type": "Card Break", "label": "Cards"},
				{"type": "Link", "label": "Gone", "link_type": "DocType", "link_to": self.MISSING},
				{"type": "Link", "label": "Users", "link_type": "DocType", "link_to": "User"},
			]
		)

		# only Administrator reaches a missing DocType, `is_item_allowed` drops it for everyone else
		for user in ("Administrator", self.USER):
			with self.subTest(user=user), self.set_user(user):
				cards = self.get_items("cards")
				self.assertEqual([[link.label for link in card["links"]] for card in cards], [["Users"]])

	def test_link_with_missing_dependency_is_marked_incomplete(self):
		self.make_workspace(
			links=[
				{"type": "Card Break", "label": "Cards"},
				{
					"type": "Link",
					"label": "Users",
					"link_type": "DocType",
					"link_to": "User",
					"dependencies": self.MISSING,
				},
			]
		)

		# deleting a DocType keeps its table, so its rows can still be counted
		self.addCleanup(frappe.cache.delete_value, "information_schema:counts")
		for count in (0, 1):
			frappe.cache.set_value("information_schema:counts", {self.MISSING: count})
			with self.subTest(count=count), self.set_user(self.USER):
				[card] = self.get_items("cards")
				[link] = card["links"]
				self.assertEqual(link.incomplete_dependencies, [self.MISSING])

	def test_missing_widget_keeps_the_other_widgets(self):
		chart = frappe.get_doc(
			{
				"doctype": "Dashboard Chart",
				"chart_name": "Test Present Workspace Chart",
				"chart_type": "Count",
				"document_type": "User",
				"based_on": "creation",
				"timeseries": 1,
				"timespan": "Last Year",
				"time_interval": "Monthly",
				"filters_json": "[]",
				"is_public": 1,
			}
		).insert()
		card = frappe.get_doc(
			{
				"doctype": "Number Card",
				"label": "Test Present Workspace Card",
				"type": "Document Type",
				"document_type": "User",
				"function": "Count",
				"filters_json": "[]",
				"is_public": 1,
			}
		).insert()
		block = frappe.get_doc(
			{"doctype": "Custom HTML Block", "name": "Test Present Workspace Block", "html": "<p></p>"}
		).insert()
		self.make_workspace(
			charts=[{"chart_name": self.MISSING}, {"chart_name": chart.name}],
			number_cards=[{"number_card_name": self.MISSING}, {"number_card_name": card.name}],
			custom_blocks=[{"custom_block_name": self.MISSING}, {"custom_block_name": block.name}],
		)

		with self.set_user(self.USER):
			for section, fieldname, name in (
				("charts", "chart_name", chart.name),
				("number_cards", "number_card_name", card.name),
				("custom_blocks", "custom_block_name", block.name),
			):
				with self.subTest(section=section):
					self.assertEqual([row.get(fieldname) for row in self.get_items(section)], [name])
