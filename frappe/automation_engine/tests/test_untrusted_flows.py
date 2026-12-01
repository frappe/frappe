# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# License: MIT. See LICENSE

import json

import frappe
from frappe.automation_engine.actions.core import IncrementFieldValue
from frappe.automation_engine.api import get_automation_capabilities, get_runs, trial_run
from frappe.automation_engine.dispatch import matches_rule
from frappe.automation_engine.events import emit
from frappe.automation_engine.registry import clear_automation_cache
from frappe.automation_engine.runner import RUN, execute_automation
from frappe.automation_engine.scheduler import _matching_names
from frappe.automation_engine.tests.test_automation_runner import make_automation, set_field, wait
from frappe.automation_engine.tests.test_events import SUBJECT_EVENT, SUBJECT_HOOKS
from frappe.core.doctype.user.test_user import test_user
from frappe.permissions import add_permission, update_permission_property
from frappe.tests import IntegrationTestCase

QUEUE = "Automation Trigger Queue"
SUBSCRIPTION = "Automation Event Subscription"
REPLY_EVENT = "tests.reply"
NOOP = [set_field("priority", "Low")]


class TestUntrustedFlowsSeeOnlyWhatTheAuthorCanRead(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		events = [REPLY_EVENT, *SUBJECT_HOOKS["automation_events"]]
		self.hooks = self.patch_hooks({"automation_events": events})
		self.hooks.__enter__()
		clear_automation_cache()
		self.author = self.enterContext(test_user(roles=["Desk User"], generated_id=True)).name
		self.hidden = frappe.get_doc({"doctype": "ToDo", "description": "admin only"}).insert()

	def tearDown(self):
		frappe.set_user("Administrator")
		self.hooks.__exit__(None, None, None)
		clear_automation_cache()

	def untrusted(self, name):
		frappe.db.set_value(
			"Automation Flow", name, {"owner": self.author, "modified_by": self.author}, update_modified=False
		)
		frappe.clear_document_cache("Automation Flow", name)
		clear_automation_cache()
		return frappe.get_doc("Automation Flow", name)

	def author_todo(self):
		frappe.set_user(self.author)
		todo = frappe.get_doc({"doctype": "ToDo", "description": "author's"}).insert()
		frappe.set_user("Administrator")
		return todo

	def test_scheduler_selects_only_records_the_author_can_read(self):
		own = self.author_todo()
		rule = self.untrusted(make_automation(NOOP, trigger_type="Scheduled", cron_expression="0 * * * *"))
		names = _matching_names(rule)
		self.assertIn(own.name, names)
		self.assertNotIn(self.hidden.name, names)

	def test_scheduler_selects_nothing_when_a_filter_reads_a_hidden_field(self):
		rule = self.untrusted(
			make_automation(
				[set_field("first_name", "x")],
				trigger_type="Scheduled",
				cron_expression="0 * * * *",
				document_type="User",
			)
		)
		for filters in ([["reset_password_key", "is", "set"]], [["Has Role", "role", "=", "System Manager"]]):
			rule.filters = json.dumps(filters)
			self.assertEqual(_matching_names(rule), [])

	def test_document_event_skips_records_the_author_cannot_read(self):
		rule = self.untrusted(make_automation(NOOP))
		self.assertFalse(matches_rule(rule, self.hidden))

	def test_queued_record_the_author_cannot_read_creates_no_run(self):
		flow = self.untrusted(make_automation(NOOP))
		row = frappe.get_doc(
			{
				"doctype": QUEUE,
				"automation": flow.name,
				"ref_doctype": "ToDo",
				"ref_name": self.hidden.name,
				"status": "Pending",
			}
		).insert(ignore_permissions=True)
		execute_automation(row.name)
		self.assertFalse(frappe.db.exists(RUN, {"automation": flow.name}))
		self.assertEqual(frappe.db.get_value(QUEUE, row.name, "status"), "Skipped")

	def test_wait_is_resumed_only_by_an_event_about_a_readable_record(self):
		todo = self.author_todo()
		params = {"event_name": REPLY_EVENT, "correlation_key": "{{ doc.name }}", "timeout_value": 2}
		params["timeout_unit"] = "Days"
		flow = self.untrusted(
			make_automation([{"step_type": "WaitForEvent", "params": json.dumps(params)}, *NOOP])
		)
		row = frappe.get_doc(
			{"doctype": QUEUE, "automation": flow.name, "ref_doctype": "ToDo", "ref_name": todo.name}
		).insert(ignore_permissions=True)
		execute_automation(row.name)

		emit(REPLY_EVENT, doc=self.hidden, correlation_key=todo.name, payload={"secret": 1})
		status = frappe.db.get_value(SUBSCRIPTION, {"event_name": REPLY_EVENT}, "status")
		self.assertEqual(status, "Waiting")
		emit(REPLY_EVENT, doc=todo, correlation_key=todo.name, payload={"reply": 1})
		status = frappe.db.get_value(SUBSCRIPTION, {"event_name": REPLY_EVENT}, "status")
		self.assertEqual(status, "Matched")

	def test_run_history_is_not_capped(self):
		flow = make_automation(NOOP)
		for _ in range(25):
			frappe.get_doc(
				{
					"doctype": RUN,
					"automation": flow,
					"status": "Success",
					"reference_doctype": "ToDo",
					"reference_name": self.hidden.name,
				}
			).insert(ignore_permissions=True)
		self.assertEqual(len(get_runs("ToDo", self.hidden.name)), 25)

	def test_increment_step_cannot_read_a_hidden_field(self):
		role = "Automation User Writer Test"
		if not frappe.db.exists("Role", role):
			frappe.get_doc({"doctype": "Role", "role_name": role}).insert()
		add_permission("User", role, 0)
		update_permission_property("User", role, 0, "write", 1)
		writer = self.enterContext(test_user(roles=["Desk User", role], generated_id=True)).name
		frappe.set_user(writer)
		with self.assertRaisesRegex(Exception, "login_after"):
			IncrementFieldValue().check_permission({"field": "login_after", "amount": 1}, "User")
		flow = frappe._dict(name="AUTO-TEST", owner=writer, modified_by=writer)
		with self.assertRaises(frappe.PermissionError):
			IncrementFieldValue().execute(
				frappe.get_doc("User", writer), {"field": "login_after", "amount": 1}, {"rule": flow}
			)

	def test_event_about_a_deleted_record_does_not_break_the_emitter(self):
		todo = self.author_todo()
		params = {"event_name": SUBJECT_EVENT, "correlation_key": "{{ doc.name }}", "timeout_value": 2}
		params["timeout_unit"] = "Days"
		flow = self.untrusted(
			make_automation([{"step_type": "WaitForEvent", "params": json.dumps(params)}, *NOOP])
		)
		row = frappe.get_doc(
			{"doctype": QUEUE, "automation": flow.name, "ref_doctype": "ToDo", "ref_name": todo.name}
		).insert(ignore_permissions=True)
		execute_automation(row.name)
		emit(SUBJECT_EVENT, correlation_key=todo.name, payload={"ref_doctype": "ToDo", "ref_name": "gone"})
		status = frappe.db.get_value(SUBSCRIPTION, {"event_name": SUBJECT_EVENT}, "status")
		self.assertEqual(status, "Waiting")

	def test_docless_event_flow_is_not_queued_without_a_readable_record(self):
		create = {"action_type": "CreateDocument", "params": json.dumps({"doctype": "ToDo"})}
		flow = self.untrusted(
			make_automation(
				[create], trigger_type="Custom Event", document_type=None, custom_event=REPLY_EVENT
			)
		)
		emit(REPLY_EVENT, payload={"value": 1})
		self.assertFalse(frappe.db.exists(QUEUE, {"automation": flow.name}))

	def test_trial_run_refuses_a_record_the_author_cannot_read(self):
		flow = self.untrusted(make_automation(NOOP))
		with self.assertRaises(frappe.PermissionError):
			trial_run(flow.name, self.hidden.name)

	def test_waiting_run_keeps_its_untrusted_start_after_an_admin_saves_the_flow(self):
		todo = self.author_todo()
		flow = make_automation(
			[wait(1), set_field("description", "{{ frappe.db.exists('ToDo', doc.name) }}")]
		)
		frappe.db.set_value("Automation Flow", flow, "modified_by", self.author, update_modified=False)
		frappe.clear_document_cache("Automation Flow", flow)
		row = frappe.get_doc(
			{"doctype": QUEUE, "automation": flow, "ref_doctype": "ToDo", "ref_name": todo.name}
		).insert(ignore_permissions=True)
		execute_automation(row.name)

		frappe.db.set_value("Automation Flow", flow, "modified_by", "Administrator", update_modified=False)
		frappe.clear_document_cache("Automation Flow", flow)
		execute_automation(frappe.db.get_value(QUEUE, {"automation": flow, "resume_run": ("is", "set")}))
		self.assertNotEqual(frappe.db.get_value("ToDo", todo.name, "description"), todo.name)

	def flow_author(self):
		role = "Automation Author Test"
		if not frappe.db.exists("Role", role):
			frappe.get_doc({"doctype": "Role", "role_name": role}).insert()
		add_permission("Automation Flow", role, 0)
		update_permission_property("Automation Flow", role, 0, "create", 1)
		add_permission("User", role, 0)
		add_permission("Role Profile", role, 0)
		return self.enterContext(test_user(roles=["Desk User", role], generated_id=True)).name

	def test_date_field_the_author_cannot_read_is_rejected_on_save(self):
		frappe.set_user(self.flow_author())
		flow = frappe.get_doc(
			{
				"doctype": "Automation Flow",
				"title": "Hidden date",
				"trigger_type": "Date Based",
				"document_type": "User",
				"date_field": "last_reset_password_key_generated_on",
				"date_direction": "Before",
			}
		)
		with self.assertRaisesRegex(frappe.PermissionError, "cannot (use|filter)"):
			flow.insert()

	def test_scheduled_filter_the_author_cannot_use_is_rejected_on_save(self):
		frappe.set_user(self.flow_author())
		flow = frappe.get_doc(
			{
				"doctype": "Automation Flow",
				"title": "Hidden filter",
				"trigger_type": "Scheduled",
				"cron_expression": "0 * * * *",
				"document_type": "User",
				"filters": json.dumps([["reset_password_key", "is", "set"]]),
			}
		)
		with self.assertRaisesRegex(frappe.PermissionError, "cannot (use|filter)"):
			flow.insert()

	def test_waiting_run_that_started_untrusted_ignores_unreadable_events_after_an_admin_save(self):
		todo = self.author_todo()
		params = {"event_name": REPLY_EVENT, "correlation_key": "{{ doc.name }}", "timeout_value": 2}
		params["timeout_unit"] = "Days"
		flow = make_automation([{"step_type": "WaitForEvent", "params": json.dumps(params)}, *NOOP])
		frappe.db.set_value("Automation Flow", flow, "modified_by", self.author, update_modified=False)
		frappe.clear_document_cache("Automation Flow", flow)
		row = frappe.get_doc(
			{"doctype": QUEUE, "automation": flow, "ref_doctype": "ToDo", "ref_name": todo.name}
		).insert(ignore_permissions=True)
		execute_automation(row.name)

		frappe.db.set_value("Automation Flow", flow, "modified_by", "Administrator", update_modified=False)
		frappe.clear_document_cache("Automation Flow", flow)
		emit(REPLY_EVENT, doc=self.hidden, correlation_key=todo.name, payload={"secret": 1})
		self.assertEqual(frappe.db.get_value(SUBSCRIPTION, {"event_name": REPLY_EVENT}, "status"), "Waiting")

	def test_field_change_on_a_field_the_author_cannot_read_does_not_match(self):
		user = frappe.get_doc("User", self.author)
		user._doc_before_save = frappe.copy_doc(user)
		user.reset_password_key = "changed"
		rule = frappe._dict(
			name="AUTO-TEST",
			owner=self.author,
			modified_by=self.author,
			trigger_type="Field Value Changed",
			trigger_field="reset_password_key",
		)
		self.assertTrue(frappe.has_permission("User", "read", doc=user, user=self.author))
		self.assertFalse(matches_rule(rule, user))

	def test_event_flow_is_not_queued_when_the_emitted_record_is_unreadable(self):
		todo = self.author_todo()
		flow = self.untrusted(make_automation(NOOP, trigger_type="Custom Event", custom_event=SUBJECT_EVENT))
		emit(SUBJECT_EVENT, doc=self.hidden, payload={"ref_doctype": "ToDo", "ref_name": todo.name})
		self.assertFalse(frappe.db.exists(QUEUE, {"automation": flow.name}))

	def test_owner_cannot_be_changed_after_the_flow_is_created(self):
		flow = self.untrusted(make_automation(NOOP))
		flow.owner = "Administrator"
		with self.assertRaises(frappe.CannotChangeConstantError):
			flow.save()

	def test_relationship_on_a_link_field_the_author_cannot_read_is_rejected(self):
		frappe.set_user(self.flow_author())
		flow = frappe.get_doc(
			{
				"doctype": "Automation Flow",
				"title": "Hidden link",
				"trigger_type": "Manual",
				"document_type": "User",
				"relationships": json.dumps([{"alias": "profile", "relationship": "role_profile_name"}]),
			}
		)
		with self.assertRaisesRegex(frappe.PermissionError, "cannot use"):
			flow.insert()

	def test_builder_hides_relationships_on_fields_the_author_cannot_read(self):
		frappe.set_user(self.flow_author())
		names = [r["name"] for r in get_automation_capabilities("User")["relationships"]]
		self.assertNotIn("role_profile_name", names)

	def test_flow_filters_match_masked_fields_on_their_real_value(self):
		todo = self.author_todo()
		frappe.make_property_setter(
			{
				"doctype": "ToDo",
				"fieldname": "description",
				"property": "mask",
				"value": "1",
				"property_type": "Check",
			}
		)
		frappe.clear_cache(doctype="ToDo")
		rule = frappe._dict(
			name="AUTO-TEST",
			owner=self.author,
			modified_by=self.author,
			trigger_type="Doc Updated",
			filters=json.dumps([["description", "=", "author's"]]),
		)
		self.assertTrue(matches_rule(rule, frappe.get_doc("ToDo", todo.name)))
