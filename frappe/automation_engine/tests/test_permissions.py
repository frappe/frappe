# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# License: MIT. See LICENSE

import json

import frappe
from frappe.automation_engine import api
from frappe.core.doctype.user.test_user import test_user
from frappe.permissions import add_permission, reset_perms, update_permission_property
from frappe.tests import IntegrationTestCase

AUTHOR_ROLE = "Automation Author Test"


def flow(document_type, action_type, params):
	return frappe.get_doc(
		{
			"doctype": "Automation Flow",
			"title": "Permissions Rule",
			"trigger_type": "Manual",
			"document_type": document_type,
			"actions": [{"action_type": action_type, "params": json.dumps(params)}],
		}
	)


class TestNonAdminAuthor(IntegrationTestCase):
	"""An author without System Manager, who can read Email Account but not change it."""

	def setUp(self):
		frappe.set_user("Administrator")
		if not frappe.db.exists("Role", AUTHOR_ROLE):
			frappe.get_doc({"doctype": "Role", "role_name": AUTHOR_ROLE}).insert()
		add_permission("Automation Flow", AUTHOR_ROLE, 0)
		for ptype in ("write", "create"):
			update_permission_property("Automation Flow", AUTHOR_ROLE, 0, ptype, 1)
		user = self.enterContext(test_user(roles=[AUTHOR_ROLE, "Inbox User"], generated_id=True))
		frappe.set_user(user.name)

	def tearDown(self):
		frappe.set_user("Administrator")

	def test_capabilities_hide_actions_the_author_cannot_use(self):
		actions = [a["action_type"] for a in api.get_automation_capabilities("Email Account")["actions"]]
		self.assertIn("SendNotification", actions)
		self.assertNotIn("SetFieldValue", actions)
		self.assertNotIn("RunScript", actions)

	def test_builder_validation_reports_steps_the_author_cannot_do(self):
		result = api.validate_action_params(
			"SetFieldValue", "Email Account", json.dumps({"field": "email_id", "value": "x"})
		)
		self.assertFalse(result["valid"])

	def test_builder_validation_reports_malformed_params(self):
		self.assertFalse(api.validate_action_params("SetFieldValue", "Email Account", "{not json")["valid"])

	def test_flow_always_runs_as_its_author(self):
		for run_as in ("Triggering User", "Document Owner", "Automation User"):
			doc = flow("Email Account", "SendNotification", {"recipients": [frappe.session.user]})
			doc.run_as, doc.automation_user = run_as, "Administrator"
			doc.insert()
			self.assertEqual((doc.run_as, doc.automation_user), ("Automation User", frappe.session.user))

	def test_checks_apply_when_a_running_flow_saves_a_flow(self):
		frappe.flags.in_automation_run = True
		self.addCleanup(setattr, frappe.flags, "in_automation_run", None)
		doc = flow("Email Account", "SendNotification", {"recipients": [frappe.session.user]})
		doc.run_as, doc.automation_user = "Automation User", "Administrator"
		self.assertEqual(doc.insert().automation_user, frappe.session.user)
		with self.assertRaises(frappe.PermissionError):
			flow("Email Account", "SetFieldValue", {"field": "email_id", "value": "x"}).insert()

	def test_saving_a_step_the_author_cannot_do_fails(self):
		with self.assertRaises(frappe.PermissionError):
			flow("Email Account", "SetFieldValue", {"field": "email_id", "value": "x"}).insert()

	def test_if_owner_permission_allows_the_step(self):
		author = frappe.session.user
		frappe.set_user("Administrator")
		add_permission("Email Account", AUTHOR_ROLE, 0)
		self.addCleanup(reset_perms, "Email Account")
		for ptype in ("write", "if_owner"):
			update_permission_property("Email Account", AUTHOR_ROLE, 0, ptype, 1)
		frappe.set_user(author)
		actions = [a["action_type"] for a in api.get_automation_capabilities("Email Account")["actions"]]
		self.assertIn("SetFieldValue", actions)
		flow("Email Account", "SetFieldValue", {"field": "email_id", "value": "x"}).insert()

	def test_an_action_that_declares_nothing_needs_write(self):
		from frappe.automation_engine.actions.base import AutomationAction, AutomationParamError

		with self.assertRaises(AutomationParamError):
			AutomationAction().check_permission({}, "Email Account")

	def test_a_step_cannot_be_changed_outside_its_flow(self):
		doc = flow("Email Account", "SendNotification", {"recipients": [frappe.session.user]}).insert()
		step = frappe.get_doc("Automation Action", doc.actions[0].name)
		step.params = json.dumps({"recipients": ["Administrator"]})
		with self.assertRaises(frappe.PermissionError):
			step.save()
		with self.assertRaises(frappe.PermissionError):
			frappe.delete_doc("Automation Action", step.name)
		doc.actions[0].params = step.params
		doc.save()

	def test_saving_a_create_step_for_a_doctype_the_author_cannot_create_fails(self):
		with self.assertRaises(frappe.PermissionError):
			flow("Email Account", "CreateDocument", {"doctype": "Server Script"}).insert()


class TestSystemManagerAuthor(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")

	def test_flow_keeps_chosen_run_as(self):
		doc = flow("Email Account", "SendNotification", {"recipients": ["Administrator"]})
		doc.run_as = "Triggering User"
		self.assertEqual(doc.insert().run_as, "Triggering User")

	def test_capabilities_list_every_action(self):
		actions = [a["action_type"] for a in api.get_automation_capabilities("Email Account")["actions"]]
		self.assertIn("SetFieldValue", actions)
		self.assertIn("RunScript", actions)
