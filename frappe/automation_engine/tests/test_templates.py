# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# License: MIT. See LICENSE

import frappe
from frappe.automation_engine.actions.base import (
	AutomationParamError,
	evaluate_condition,
	is_trusted_flow,
	render_flow_template,
	render_value,
)
from frappe.automation_engine.actions.core import (
	CreateDocument,
	RunScript,
	SendNotification,
	SetFieldValue,
)
from frappe.automation_engine.conditions import _render_filters
from frappe.automation_engine.dispatch import matches_rule
from frappe.automation_engine.registry import clear_automation_cache, get_automations_for
from frappe.automation_engine.relationships import get_relationship_targets
from frappe.automation_engine.runner import (
	_execution_user,
	_run_values,
	_skip_detail,
	_target_permission,
	rule_as_started,
)
from frappe.automation_engine.scheduler import _condition_filtered, _matching_names
from frappe.core.doctype.user.test_user import test_user
from frappe.tests import IntegrationTestCase


def make_todo(**kwargs):
	return frappe.get_doc({"doctype": "ToDo", "description": "x", **kwargs}).insert()


class TestFlowTemplates(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self.todo = make_todo(description="hello")

	def tearDown(self):
		frappe.set_user("Administrator")

	def make_user(self, roles):
		return self.enterContext(test_user(roles=roles, generated_id=True)).name

	def flow_by(self, owner, modified_by=None):
		return {"rule": frappe._dict(name="AUTO-TEST", owner=owner, modified_by=modified_by or owner)}

	def non_admin_flow(self):
		return self.flow_by(self.make_user(["Desk User"]))

	def test_non_admin_flow_template_cannot_call_frappe(self):
		with self.assertRaises(frappe.ValidationError):
			render_value("{{ frappe.get_all('User', pluck='name') }}", self.todo, self.non_admin_flow())

	def test_non_admin_flow_template_renders_document_fields(self):
		context = self.non_admin_flow()
		self.assertEqual(render_value("Note: {{ doc.description }}", self.todo, context), "Note: hello")

	def test_non_admin_flow_template_cannot_call_document_methods(self):
		with self.assertRaises(frappe.ValidationError):
			render_value("{{ doc.db_set('description', 'changed') }}", self.todo, self.non_admin_flow())
		self.assertEqual(frappe.db.get_value("ToDo", self.todo.name, "description"), "hello")

	def test_non_admin_flow_template_keeps_date_helpers(self):
		rendered = render_value(
			"{{ frappe.utils.add_days('2026-01-01', 2) }}", self.todo, self.non_admin_flow()
		)
		self.assertEqual(rendered, "2026-01-03")

	def test_non_admin_flow_template_cannot_read_users_or_files(self):
		for helper in ("get_user_info_for_avatar('Administrator')", "pdf_to_base64('x.pdf')"):
			with self.assertRaises(frappe.ValidationError):
				render_value("{{ frappe.utils.%s }}" % helper, self.todo, self.non_admin_flow())

	def test_non_admin_flow_template_cannot_read_or_create_records(self):
		helpers = (
			"map_trackers({'utm_source': 'flow-made'}, True)",
			"parse_and_map_trackers_from_url('https://x.test/?utm_source=flow-made', True)",
			"add_trackers_to_url('https://x.test', 'flow-made', 'a')",
			"evaluate_filters(doc, [['ToDo', 'name', 'descendants of', 'x']])",
		)
		for helper in helpers:
			with self.assertRaises(frappe.ValidationError):
				render_value("{{ frappe.utils.%s }}" % helper, self.todo, self.non_admin_flow())
		self.assertFalse(frappe.db.exists("UTM Source", "flow-made"))

	def test_non_admin_flow_reads_a_field_named_like_a_dict_method(self):
		sidebar = frappe.get_doc({"doctype": "Workspace Sidebar", "items": [{"label": "A"}, {"label": "B"}]})
		context = self.non_admin_flow()
		template = "{% for row in doc.items %}{{ row.label }}{% endfor %}"
		self.assertEqual(render_value(template, sidebar, context), "AB")
		self.assertTrue(evaluate_condition(context["rule"], "doc.items[1].label == 'B'", {"doc": sidebar}))
		rows = frappe.parse_json(render_value("{{ doc | json }}", sidebar, context))["items"]
		self.assertEqual([row["label"] for row in rows], ["A", "B"])

	def test_non_admin_flow_template_formats_a_field(self):
		rendered = render_value("{{ doc.get_formatted('status') }}", self.todo, self.non_admin_flow())
		self.assertEqual(rendered, "Open")
		positional = "{{ doc.get_formatted('status', doc, None, False, True) }}"
		self.assertEqual(render_value(positional, self.todo, self.non_admin_flow()), "Open")

	def test_non_admin_flow_template_formats_a_multiselect_table(self):
		group = frappe.get_doc({"doctype": "User Group", "user_group_members": [{"user": "Administrator"}]})
		template = "{{ doc.get_formatted('user_group_members') }}"
		self.assertIn("Administrator", render_value(template, group, self.non_admin_flow()))

	def test_non_admin_flow_template_lists_field_names(self):
		rendered = render_value(
			"{% for key in doc %}{{ key }} {% endfor %}", self.todo, self.non_admin_flow()
		)
		self.assertIn("description", rendered.split())

	def test_non_admin_step_needs_only_its_declared_permission_to_run(self):
		non_admin, admin = self.non_admin_flow(), self.flow_by("Administrator")
		self.assertEqual(_target_permission(SendNotification(), non_admin), "read")
		self.assertEqual(_target_permission(SetFieldValue(), non_admin), "write")
		self.assertEqual(_target_permission(SendNotification(), admin), "write")
		self.assertEqual(_target_permission(RunScript(), non_admin), "write")
		self.assertEqual(_target_permission(CreateDocument(), non_admin), "read")

	def test_system_manager_flow_template_keeps_frappe_helpers(self):
		context = self.flow_by(self.make_user(["System Manager"]))
		self.assertEqual(
			render_value("{{ frappe.db.exists('ToDo', doc.name) }}", self.todo, context), self.todo.name
		)

	def test_admin_saving_a_non_admin_flow_does_not_trust_it(self):
		context = self.flow_by(self.make_user(["Desk User"]), modified_by="Administrator")
		with self.assertRaises(frappe.ValidationError):
			render_value("{{ frappe.get_all('User') }}", self.todo, context)

	def test_non_admin_saving_an_admin_flow_does_not_trust_it(self):
		context = self.flow_by("Administrator", modified_by=self.make_user(["Desk User"]))
		with self.assertRaises(frappe.ValidationError):
			render_value("{{ frappe.get_all('User') }}", self.todo, context)

	def test_non_admin_flow_template_hides_fields_above_author_permlevel(self):
		target = frappe.get_doc("User", self.make_user(["Desk User"]))
		target.db_set("reset_password_key", "secret-key")
		author = self.make_user(["Desk User"])
		frappe.set_user(author)
		rendered = render_value("{{ doc.reset_password_key }}", target.reload(), self.flow_by(author))
		self.assertNotIn("secret-key", rendered)

	def test_email_template_keeps_frappe_helpers_in_non_admin_flow(self):
		template = frappe.get_doc(
			{
				"doctype": "Email Template",
				"name": "Automation Trusted Template",
				"subject": "Hi {{ doc.description }}",
				"response": "{{ frappe.db.exists('ToDo', doc.name) }}",
			}
		).insert(ignore_permissions=True)
		subject, message = SendNotification()._content(
			{"email_template": template.name}, self.todo, self.non_admin_flow()
		)
		self.assertEqual((subject, message), ("Hi hello", self.todo.name))

	def test_non_admin_filter_value_cannot_call_frappe(self):
		context = {**self.non_admin_flow(), "records": {}}
		filters = [["ToDo", "description", "=", "{{ frappe.db.sql('select name from tabUser') }}"]]
		with self.assertRaises(frappe.ValidationError):
			_render_filters(filters, context)


class TestFlowConditions(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self.todo = make_todo(description="hello")
		author = self.enterContext(test_user(roles=["Desk User"], generated_id=True)).name
		self.rule = frappe._dict(
			name="AUTO-TEST", owner=author, modified_by=author, trigger_type="Doc Updated", filters=None
		)

	def test_non_admin_step_condition_reads_document_fields(self):
		self.assertTrue(evaluate_condition(self.rule, "doc.description == 'hello'", {"doc": self.todo}))

	def test_non_admin_step_condition_cannot_call_document_methods(self):
		values = {"doc": self.todo, "context": {"rule": frappe.get_doc("ToDo", self.todo.name)}}
		for condition in ("doc.db_set('description', 'x')", "context.rule.db_set('description', 'x')"):
			with self.assertRaises((AttributeError, TypeError)):
				evaluate_condition(self.rule, condition, values)
		self.assertEqual(frappe.db.get_value("ToDo", self.todo.name, "description"), "hello")

	def test_non_admin_flow_condition_cannot_call_document_methods(self):
		self.rule.condition = "doc.db_set('description', 'x') or True"
		self.assertFalse(matches_rule(self.rule, self.todo))
		self.assertEqual(frappe.db.get_value("ToDo", self.todo.name, "description"), "hello")

	def test_flow_without_owner_is_not_trusted(self):
		self.assertFalse(is_trusted_flow(frappe._dict(name="AUTO-TEST")))

	def test_non_admin_condition_reads_event_and_run(self):
		run = frappe._dict(creation="2026-01-01")
		values = {"doc": self.todo, "context": {"event": {"outcome": "Matched"}, "run": run}}
		condition = "context['event']['outcome'] == 'Matched' and context.run.creation == '2026-01-01'"
		self.assertTrue(evaluate_condition(self.rule, condition, values))


class TestNonAdminFlowAtRunTime(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		clear_automation_cache()
		self.author = self.enterContext(test_user(roles=["Desk User"], generated_id=True)).name
		self.todo = make_todo(description="hello")
		flow = frappe.get_doc(
			{
				"doctype": "Automation Flow",
				"title": "Untrusted Rule",
				"trigger_type": "Doc Updated",
				"document_type": "ToDo",
				"condition": "doc.db_set('description', 'x') or True",
				"run_as": "Automation User",
				"automation_user": "Administrator",
				"enabled": 1,
				"actions": [
					{"action_type": "SetFieldValue", "params": '{"field": "priority", "value": "Low"}'}
				],
			}
		).insert()
		frappe.db.set_value(
			"Automation Flow",
			flow.name,
			{"owner": self.author, "modified_by": self.author},
			update_modified=False,
		)
		clear_automation_cache()
		frappe.clear_document_cache("Automation Flow", flow.name)
		self.flow = frappe.get_doc("Automation Flow", flow.name)

	def tearDown(self):
		frappe.set_user("Administrator")
		clear_automation_cache()

	def test_admin_triggering_a_non_admin_flow_does_not_trust_it(self):
		rule = next(r for r in get_automations_for("ToDo") if r.name == self.flow.name)
		self.assertFalse(matches_rule(rule, self.todo))
		self.assertEqual(frappe.db.get_value("ToDo", self.todo.name, "description"), "hello")

	def test_non_admin_flow_runs_as_its_author_whatever_was_saved(self):
		self.assertEqual(_execution_user(self.flow, frappe._dict(), self.todo), self.author)

	def test_skipped_step_log_hides_fields_above_author_permlevel(self):
		target = frappe.get_doc("User", self.author)
		target.db_set("reset_password_key", "secret-key")
		frappe.set_user(self.author)
		step = {"step_condition": "doc.reset_password_key == 'x'"}
		detail = _skip_detail(step, target.reload(), {"rule": self.flow, "records": {}})
		self.assertNotIn("secret-key", frappe.as_json(detail))

	def test_record_alias_named_context_cannot_make_a_flow_trusted(self):
		context = {"rule": self.flow, "records": {"context": {"doctype": "ToDo", "name": self.todo.name}}}
		filters = [["ToDo", "description", "=", "{{ frappe.db.sql('select 1') }} context"]]
		with self.assertRaises(frappe.ValidationError):
			_render_filters(filters, context)

	def test_flow_condition_hides_fields_the_author_cannot_read(self):
		target = frappe.get_doc("User", self.author)
		target.db_set("reset_password_key", "secret-key")
		rule = frappe._dict(name="AUTO-TEST", owner=self.author, modified_by=self.author)
		condition = "doc.reset_password_key == 'secret-key'"
		self.assertFalse(evaluate_condition(rule, condition, {"doc": target.reload()}))

	def test_flow_filters_and_trigger_field_hide_what_the_author_cannot_read(self):
		target = frappe.get_doc("User", self.author)
		target.db_set("reset_password_key", "secret-key")
		target.reload()
		rule = frappe._dict(name="AUTO-TEST", owner=self.author, modified_by=self.author)
		rule.filters = '[["reset_password_key", "=", "secret-key"]]'
		self.assertFalse(matches_rule(rule, target))
		rule.update(owner="Administrator", modified_by="Administrator")
		self.assertTrue(matches_rule(rule, target))

		target.reset_password_key = "changed"
		target._doc_before_save = frappe.get_doc("User", self.author)
		changed = frappe._dict(
			name="AUTO-TEST", trigger_type="Field Value Changed", trigger_field="reset_password_key"
		)
		changed.update(owner=self.author, modified_by=self.author)
		self.assertFalse(matches_rule(changed, target))
		changed.update(owner="Administrator", modified_by="Administrator")
		self.assertTrue(matches_rule(changed, target))

	def test_email_template_sees_only_fields_the_author_can_read(self):
		target = frappe.get_doc("User", self.author)
		target.db_set("reset_password_key", "secret-key")
		template = frappe.get_doc(
			{
				"doctype": "Email Template",
				"name": "Automation Hidden Field Template",
				"subject": "{{ doc.name }}",
				"response": "key={{ doc.reset_password_key }} {{ frappe.db.exists('User', doc.name) }}",
			}
		).insert()
		params = {"email_template": template.name}
		subject, message = SendNotification()._content(params, target.reload(), {"rule": self.flow})
		self.assertEqual(subject, self.author)
		self.assertNotIn("secret-key", message)
		self.assertIn(self.author, message)

	def test_flow_filter_on_assignment_still_matches(self):
		self.todo._assign = '["someone@example.com"]'
		self.share_todo()
		rule = frappe._dict(name="AUTO-TEST", owner=self.author, modified_by=self.author)
		rule.filters = '[["_assign", "like", "%someone@example.com%"]]'
		self.assertTrue(matches_rule(rule, self.todo))
		rule.filters = '[["_assign", "like", "%nobody@example.com%"]]'
		self.assertFalse(matches_rule(rule, self.todo))

	def share_todo(self):
		frappe.share.add("ToDo", self.todo.name, self.author, flags={"ignore_share_permission": True})

	def test_flow_skips_a_record_its_author_cannot_read(self):
		rule = frappe._dict(name="AUTO-TEST", owner=self.author, modified_by=self.author)
		self.assertFalse(matches_rule(rule, self.todo))
		self.share_todo()
		self.assertTrue(matches_rule(rule, self.todo))
		rule.update(owner="Administrator", modified_by="Administrator")
		self.assertTrue(matches_rule(rule, make_todo()))

	def test_scheduled_flow_selects_only_records_its_author_can_read(self):
		hidden = make_todo(description="scheduled")
		self.todo.db_set("description", "scheduled")
		self.share_todo()
		rule = frappe._dict(name="AUTO-TEST", owner=self.author, modified_by=self.author)
		rule.update(document_type="ToDo", filters='[["description", "=", "scheduled"]]')
		self.assertEqual(_matching_names(rule), [self.todo.name])
		rule.update(owner="Administrator", modified_by="Administrator")
		self.assertCountEqual(_matching_names(rule), [self.todo.name, hidden.name])

	def test_resumed_run_keeps_the_trust_it_started_with(self):
		context = {"steps": {}, "records": {}, "branches": {}, "untrusted_author": self.author}
		run = frappe._dict(run_state=_run_values("Waiting", [], None, context)["run_state"])
		frappe.db.set_value(
			"Automation Flow", self.flow.name, "modified_by", "Administrator", update_modified=False
		)
		frappe.db.set_value(
			"Automation Flow", self.flow.name, "owner", "Administrator", update_modified=False
		)
		saved_by_admin = frappe.get_doc("Automation Flow", self.flow.name)
		self.assertTrue(is_trusted_flow(saved_by_admin))
		resumed = rule_as_started(saved_by_admin, run)
		self.assertFalse(is_trusted_flow(resumed))
		self.assertEqual(_execution_user(resumed, frappe._dict(), None), self.author)
		self.assertIs(rule_as_started(saved_by_admin, frappe._dict(run_state=None)), saved_by_admin)

	def test_scheduled_condition_hides_fields_the_author_cannot_read(self):
		frappe.get_doc("User", self.author).db_set("reset_password_key", "secret-key")
		rule = frappe._dict(
			name="AUTO-TEST",
			owner=self.author,
			modified_by=self.author,
			document_type="User",
			condition="doc.reset_password_key == 'secret-key'",
			filters=None,
		)
		self.assertEqual(_condition_filtered(rule, [self.author]), [])

	def test_non_admin_flow_cannot_run_an_inline_script(self):
		with self.assertRaises(frappe.PermissionError):
			RunScript().execute(self.todo, {"script": "x = 1"}, {"rule": self.flow})


class TestMissingRule(IntegrationTestCase):
	def test_template_without_a_rule_renders_plain_data(self):
		with self.assertRaises(frappe.ValidationError):
			render_flow_template("{{ frappe.get_all('User') }}", {}, None)

	def test_step_with_unknown_target_doctype_cannot_be_checked(self):
		with self.assertRaises(AutomationParamError):
			SetFieldValue().check_permission({"field": "x", "value": "y"}, None)
