from unittest.mock import patch

import frappe
from frappe.client import get_list
from frappe.flow.doctype.flow_skill.flow_skill import sync_skills
from frappe.flow.lib.trigger import sync_triggers
from frappe.flow.tools.builtins import sync_builtin_tools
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
			).insert(ignore_permissions=True)  # these apps are not installed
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


class TestSiteRecordsOfAnApp(IntegrationTestCase):
	"""A record made on the site belongs to its `app`; only Is Standard says that an app ships it."""

	def setUp(self):
		sync_builtin_tools()
		model = frappe.get_doc(
			{"doctype": "Flow Model", "title": "Site Records Model", "model_id": "openai/gpt-4o-mini"}
		).insert()
		self.agent = {"doctype": "Flow Agent", "model": model.name, "instructions": "Be terse."}
		runner = frappe.get_doc({**self.agent, "title": "Site Runner"}).insert()
		self.definitions = (
			self.agent,
			{"doctype": "Flow Skill", "description": "How to greet.", "instructions": "Say hello."},
			{
				"doctype": "Flow Trigger",
				"agent": runner.name,
				"event": "Scheduled",
				"cron_expression": "0 9 * * *",
				"prompt_template": "Greet.",
			},
		)
		user = frappe.get_doc(
			{"doctype": "User", "email": "site-records@example.com", "first_name": "Site"}
		).insert(ignore_permissions=True)
		user.add_roles("System Manager")
		frappe.set_user(user.name)

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()

	def refused(self, message: str):
		return self.assertRaisesRegex(frappe.ValidationError, message)

	def test_the_site_makes_records_of_an_app_but_never_standard_ones(self):
		for definition in self.definitions:
			doctype = definition["doctype"]
			new = {**definition, "title": "Site Greeter", "app": "frappe"}
			with self.subTest(doctype):
				doc = frappe.get_doc(new).insert()
				self.assertEqual((doc.reload().app, doc.is_system_generated), ("frappe", 0))

				with self.refused("Only an app can create a standard"):
					frappe.get_doc({**new, "title": "Standard Greeter", "is_system_generated": 1}).insert()
				with self.refused("Only an app can create a standard"):
					doc.update({"is_system_generated": 1}).save()
				with self.refused("cannot contain /"):
					frappe.get_doc({**new, "title": "frappe/greeter"}).insert()
				with self.refused("cannot contain /"):
					frappe.rename_doc(doctype, doc.name, "frappe/greeter")

	def test_app_is_an_installed_one_and_locked_on_a_standard_record(self):
		for definition in self.definitions:
			doctype = definition["doctype"]
			new = {**definition, "title": "Site Greeter", "enabled": 1}
			with self.subTest(doctype):
				with self.refused("App helpdesk is not installed"):
					frappe.get_doc({**new, "app": "helpdesk"}).insert()
				doc = frappe.get_doc(new).insert()
				with self.refused("App helpdesk is not installed"):
					doc.update({"app": "helpdesk"}).save()
				doc.reload().update({"app": "frappe"}).save()

				# the record outlives its app
				frappe.db.set_value(doctype, doc.name, "app", "helpdesk")
				doc.reload().update({"enabled": 0}).save()

				frappe.db.set_value(doctype, doc.name, "is_system_generated", 1)
				with self.refused("Cannot change App of standard"):
					doc.reload().update({"app": "frappe"}).save()

	def test_syncs_leave_the_sites_records_of_an_app(self):
		for definition in self.definitions:
			frappe.get_doc({**definition, "title": "Site Greeter", "app": "frappe"}).insert()
		frappe.set_user("Administrator")
		with patch("flow_harness.session.skills.list_skill_files", return_value=([], False)):
			self.assertEqual(sync_skills(), [])
		with self.patch_hooks({"flow_triggers": []}):
			sync_triggers()
		for definition in self.definitions:
			self.assertEqual(frappe.db.get_value(definition["doctype"], "Site Greeter", "app"), "frappe")
