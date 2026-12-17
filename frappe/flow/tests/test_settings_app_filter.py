import frappe
from frappe.client import get_list
from frappe.tests import IntegrationTestCase


class TestSettingsAppFilter(IntegrationTestCase):
	"""The filter @framework/ui's FlowSettingsPanel adds for its `app` prop, with its search."""

	def test_app_lists_its_own_and_the_sites_records(self):
		for title, app in (
			("Filter own", "helpdesk"),
			("Filter site", None),
			("Filter frappe", "frappe"),
			("Filter other", "crm"),
		):
			frappe.get_doc(
				{
					"doctype": "Flow Skill",
					"title": title,
					"description": "Used by the app filter test.",
					"instructions": "Say hello.",
					"app": app,
				}
			).insert(ignore_permissions=True)  # only an app's own code may set `app`
		search = [["title", "like", "%Filter%"], ["description", "like", "%Filter%"]]

		def titles(filters: dict) -> set[str]:
			rows = get_list("Flow Skill", ["title"], filters=filters, or_filters=search)
			return {row.title for row in rows}

		self.assertEqual(titles({"app": ["in", ["helpdesk", ""]]}), {"Filter own", "Filter site"})
		self.assertEqual(
			titles({"app": ["in", ["helpdesk", "frappe", ""]]}),
			{"Filter own", "Filter site", "Filter frappe"},
		)
		self.assertEqual(titles({}), {"Filter own", "Filter site", "Filter frappe", "Filter other"})
