# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# License: MIT. See LICENSE

import frappe
from frappe.automation_engine.actions.base import render_value
from frappe.automation_engine.actions.core import SendNotification
from frappe.automation_engine.conditions import _render_filters
from frappe.core.doctype.user.test_user import test_user
from frappe.tests import IntegrationTestCase


def make_todo(**kwargs):
	return frappe.get_doc({"doctype": "ToDo", "description": "x", **kwargs}).insert()


class TestFlowTemplates(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self.todo = make_todo(description="hello")

	def saved_by(self, roles):
		user = self.enterContext(test_user(roles=roles, generated_id=True))
		return {"rule": frappe._dict(modified_by=user.name)}

	def test_non_admin_flow_template_cannot_call_frappe(self):
		context = self.saved_by(["Desk User"])
		with self.assertRaises(frappe.ValidationError):
			render_value("{{ frappe.get_all('User', pluck='name') }}", self.todo, context)

	def test_non_admin_flow_template_renders_document_fields(self):
		context = self.saved_by(["Desk User"])
		self.assertEqual(render_value("Note: {{ doc.description }}", self.todo, context), "Note: hello")

	def test_non_admin_flow_template_cannot_call_document_methods(self):
		context = self.saved_by(["Desk User"])
		with self.assertRaises(frappe.ValidationError):
			render_value("{{ doc.db_set('description', 'changed') }}", self.todo, context)
		self.assertEqual(frappe.db.get_value("ToDo", self.todo.name, "description"), "hello")

	def test_system_manager_flow_template_keeps_frappe_helpers(self):
		context = self.saved_by(["System Manager"])
		self.assertEqual(
			render_value("{{ frappe.db.exists('ToDo', doc.name) }}", self.todo, context), self.todo.name
		)

	def test_non_admin_email_template_cannot_call_frappe(self):
		template = frappe.get_doc(
			{
				"doctype": "Email Template",
				"name": "Automation Data Only Template",
				"subject": "Hi {{ doc.description }}",
				"response": "{{ frappe.get_all('User') }}",
			}
		).insert(ignore_permissions=True)
		context = self.saved_by(["Desk User"])
		with self.assertRaises(frappe.ValidationError):
			SendNotification()._content({"email_template": template.name}, self.todo, context)

	def test_non_admin_filter_value_cannot_call_frappe(self):
		context = {**self.saved_by(["Desk User"]), "records": {}}
		filters = [["ToDo", "description", "=", "{{ frappe.db.sql('select name from tabUser') }}"]]
		with self.assertRaises(frappe.ValidationError):
			_render_filters(filters, context)
