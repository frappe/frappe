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
		self.author = user.name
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

	def user_flow(self, **fields):
		doc = flow("User", "SendNotification", {"recipients": [frappe.session.user]})
		doc.update(fields)
		return doc

	def test_trigger_and_date_fields_the_author_cannot_read_are_rejected(self):
		for fields in (
			{"trigger_type": "Field Value Changed", "trigger_field": "reset_password_key"},
			{"trigger_type": "Date Based", "date_field": "last_reset_password_key_generated_on"},
		):
			with self.assertRaises(frappe.PermissionError):
				self.user_flow(**fields).insert()

	def test_filters_the_author_cannot_read_are_rejected(self):
		for row in (
			["reset_password_key", "=", "x"],
			["Has Role", "role", "=", "System Manager"],
			["role_profile_name.role_profile", "=", "x"],
		):
			with self.assertRaises(frappe.PermissionError):
				self.user_flow(filters=json.dumps([["enabled", "=", 1], "or", [row]])).insert()
		readable = flow("Email Account", "SendNotification", {"recipients": [frappe.session.user]})
		readable.filters = json.dumps([["owner", "=", "Administrator"], ["email_id", "like", "%a%"]])
		readable.insert()

	def test_field_above_the_authors_write_level_cannot_be_set(self):
		from frappe.automation_engine.actions.core import SetFieldValue

		frappe.set_user("Administrator")
		add_permission("User", AUTHOR_ROLE, 0)
		self.addCleanup(reset_perms, "User")
		update_permission_property("User", AUTHOR_ROLE, 0, "write", 1)
		frappe.set_user(self.author)
		SetFieldValue().check_permission({"field": "first_name", "value": "x"}, "User")
		with self.assertRaises(frappe.ValidationError):
			SetFieldValue().check_permission({"field": "reset_password_key", "value": "x"}, "User")

	def test_created_document_cannot_set_a_field_above_the_authors_write_level(self):
		from frappe.automation_engine.actions.core import CreateDocument

		frappe.set_user("Administrator")
		add_permission("User", AUTHOR_ROLE, 0)
		self.addCleanup(reset_perms, "User")
		update_permission_property("User", AUTHOR_ROLE, 0, "create", 1)
		frappe.set_user(self.author)
		CreateDocument().check_permission({"doctype": "User", "values": {"first_name": "x"}}, None)
		with self.assertRaises(frappe.ValidationError):
			CreateDocument().check_permission(
				{"doctype": "User", "values": '{"reset_password_key": "x"}'}, None
			)

	def test_step_with_no_document_needs_a_system_manager(self):
		actions = [a["action_type"] for a in api.get_automation_capabilities("Email Account")["actions"]]
		self.assertNotIn("CallWebhook", actions)
		self.assertIn("CreateDocument", actions)
		with self.assertRaises(frappe.PermissionError):
			flow("Email Account", "CallWebhook", {"url": "https://example.com"}).insert()

	def test_system_manager_saving_the_authors_flow_is_held_to_the_author(self):
		doc = flow("Email Account", "SendNotification", {"recipients": [self.author]}).insert()
		frappe.set_user("Administrator")
		doc.reload()
		doc.run_as = "Triggering User"
		doc.save()
		self.assertEqual((doc.run_as, doc.automation_user), ("Automation User", self.author))
		doc.actions[0].action_type = "SetFieldValue"
		doc.actions[0].params = json.dumps({"field": "email_id", "value": "x"})
		doc.enabled = 1
		with self.assertRaises(frappe.PermissionError):
			doc.save()

	def test_system_manager_can_switch_off_a_flow_whose_author_is_disabled(self):
		doc = flow("Email Account", "SendNotification", {"recipients": [self.author]}).insert()
		frappe.set_user("Administrator")
		frappe.db.set_value("User", self.author, "enabled", 0)
		doc.reload()
		doc.enabled = 0
		doc.save()
		doc.enabled = 1
		with self.assertRaises(frappe.ValidationError):
			doc.save()

	def test_system_manager_can_switch_off_a_flow_whose_author_lost_access(self):
		doc = flow("Email Account", "SendNotification", {"recipients": [self.author]})
		doc.filters = json.dumps([["email_id", "like", "%a%"]])
		doc.insert()
		frappe.set_user("Administrator")
		frappe.db.delete("Has Role", {"parent": self.author, "role": "Inbox User"})
		frappe.clear_cache(user=self.author)
		doc.reload()
		doc.enabled = 0
		doc.save()
		doc.enabled = 1
		with self.assertRaises(frappe.PermissionError):
			doc.save()

	def test_script_step_needs_write_on_its_target(self):
		from frappe.automation_engine.actions.core import RunScript

		frappe.set_user("Administrator")
		add_permission("Server Script", AUTHOR_ROLE, 0)
		self.addCleanup(reset_perms, "Server Script")
		frappe.set_user(self.author)
		RunScript().check_permission({"server_script": "x"}, None)
		with self.assertRaises(frappe.ValidationError):
			RunScript().check_permission({"script": "x = 1"}, None)
		with self.assertRaises(frappe.ValidationError):
			RunScript().check_permission({"server_script": "x"}, "Email Account")
		self.assertFalse(RunScript().permitted("Email Account"))

	def test_editing_a_system_managers_flow_keeps_its_run_as(self):
		frappe.set_user("Administrator")
		doc = flow("Email Account", "SendNotification", {"recipients": ["Administrator"]})
		doc.run_as = "Triggering User"
		doc.insert()
		frappe.set_user(self.author)
		doc.reload()
		doc.title, doc.run_as, doc.automation_user = "Renamed", "Automation User", self.author
		doc.save()
		self.assertEqual(doc.title, "Renamed")
		self.assertEqual((doc.run_as, doc.automation_user), ("Triggering User", "Administrator"))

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
