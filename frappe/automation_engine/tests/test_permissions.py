# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# License: MIT. See LICENSE

import json

import frappe
from frappe.automation_engine import api
from frappe.core.doctype.user.test_user import test_user
from frappe.permissions import add_permission, update_permission_property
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

	def test_permitted_doctypes_follow_role_permissions(self):
		readable = api.get_permitted_doctypes("read", "Email Account")
		self.assertIn("Email Account", readable)
		self.assertNotIn("Email Account", api.get_permitted_doctypes("create", "Email Account"))
		self.assertNotIn("Server Script", api.get_permitted_doctypes("read", "Server Script"))

	def test_builder_validation_reports_steps_the_author_cannot_do(self):
		result = api.validate_action_params(
			"SetFieldValue", "Email Account", json.dumps({"field": "email_id", "value": "x"})
		)
		self.assertFalse(result["valid"])

	def test_builder_validation_reports_malformed_params(self):
		self.assertFalse(api.validate_action_params("SetFieldValue", "Email Account", "{not json")["valid"])

	def test_filter_on_a_field_the_author_cannot_read_is_rejected(self):
		frappe.set_user("Administrator")
		author = self.enterContext(test_user(roles=[AUTHOR_ROLE, "Desk User"], generated_id=True))
		frappe.set_user(author.name)
		doc = flow("User", "SendNotification", {"recipients": [author.name]})
		doc.filters = json.dumps([["reset_password_key", "=", "x"]])
		with self.assertRaises(frappe.PermissionError):
			doc.insert()

	def author_with_user_read(self):
		frappe.set_user("Administrator")
		author = self.enterContext(test_user(roles=[AUTHOR_ROLE, "Desk User"], generated_id=True))
		frappe.set_user(author.name)
		return author.name

	def test_child_table_filter_the_author_cannot_read_is_rejected(self):
		author = self.author_with_user_read()
		doc = flow("User", "SendNotification", {"recipients": [author]})
		doc.filters = json.dumps([["Has Role", "role", "=", "System Manager"]])
		with self.assertRaises(frappe.PermissionError):
			doc.insert()

	def test_trigger_field_the_author_cannot_read_is_rejected(self):
		author = self.author_with_user_read()
		doc = flow("User", "SendNotification", {"recipients": [author]})
		doc.trigger_type, doc.trigger_field = "Field Value Changed", "reset_password_key"
		with self.assertRaises(frappe.PermissionError):
			doc.insert()

	def test_flow_on_a_doctype_the_author_cannot_read_is_rejected(self):
		with self.assertRaises(frappe.PermissionError):
			flow("Server Script", "SendNotification", {"recipients": [frappe.session.user]}).insert()

	def test_runs_are_listed_only_to_users_who_can_read_them(self):
		frappe.set_user("Administrator")
		todo = frappe.get_doc(
			{"doctype": "ToDo", "description": "x", "allocated_to": "Administrator"}
		).insert()
		admin_flow = flow("ToDo", "SendNotification", {"recipients": ["Administrator"]}).insert()
		frappe.get_doc(
			{
				"doctype": "Automation Run",
				"automation": admin_flow.name,
				"status": "Success",
				"reference_doctype": "ToDo",
				"reference_name": todo.name,
			}
		).insert(ignore_permissions=True)
		frappe.share.add("ToDo", todo.name, self.author, read=1, flags={"ignore_share_permission": True})
		frappe.set_user(self.author)
		self.assertEqual(api.get_runs("ToDo", todo.name), [])

	def test_output_alias_named_context_is_rejected(self):
		doc = flow("Email Account", "SendNotification", {"recipients": [frappe.session.user]})
		doc.actions[0].output_alias = "context"
		with self.assertRaises(frappe.ValidationError):
			doc.insert()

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

	def test_permitted_doctypes_list_every_doctype(self):
		self.assertIn("Server Script", api.get_permitted_doctypes("create", "Server Script"))
