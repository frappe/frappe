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

	def test_system_manager_does_not_get_widgets_on_unreadable_doctypes(self):
		user = frappe.get_doc(
			doctype="User",
			email="workspace-system-manager@example.com",
			first_name="Workspace",
			send_welcome_email=0,
			roles=[{"role": "System Manager"}],
		).insert()
		cards = [make_number_card(doctype) for doctype in ("ToDo", "Web Page")]
		charts = [make_dashboard_chart(doctype) for doctype in ("ToDo", "Web Page")]
		workspace = frappe.get_doc(
			doctype="Workspace",
			label="Test System Manager Widgets",
			title="Test System Manager Widgets",
			public=1,
			module="Desk",
			content="[]",
			number_cards=[{"number_card_name": card, "label": card} for card in cards],
			charts=[{"chart_name": chart, "label": chart} for chart in charts],
		).insert()

		with self.set_user(user.name):
			page = get_desktop_page({"name": workspace.name})

		self.assertEqual([c.number_card_name for c in page["number_cards"]["items"]], [cards[0]])
		self.assertEqual([c.chart_name for c in page["charts"]["items"]], [charts[0]])


def make_number_card(doctype):
	return (
		frappe.get_doc(
			doctype="Number Card",
			label=f"Test {doctype} Count",
			type="Document Type",
			document_type=doctype,
			function="Count",
		)
		.insert()
		.name
	)


def make_dashboard_chart(doctype):
	return (
		frappe.get_doc(
			doctype="Dashboard Chart",
			chart_name=f"Test {doctype} Chart",
			chart_type="Count",
			document_type=doctype,
			based_on="creation",
			timespan="Last Year",
			time_interval="Monthly",
			timeseries=1,
			filters_json="[]",
		)
		.insert()
		.name
	)
