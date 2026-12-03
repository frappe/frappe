# Copyright (c) 2026, Frappe Technologies and contributors
# License: MIT. See LICENSE

from datetime import timedelta
from typing import Any
from unittest.mock import patch

import frappe
from frappe.flow import Agent, Trigger
from frappe.flow.assistant import ASSISTANT_AGENT_NAME
from frappe.flow.daemon.client import DaemonClient
from frappe.flow.lib.trigger import sync_triggers
from frappe.flow.permissions import FLOW_USER_ROLE
from frappe.flow.tests.test_fake_daemon import FakeDaemon
from frappe.flow.tools.builtins import sync_builtin_tools
from frappe.flow.triggers import dispatch, dispatch_scheduled, fire
from frappe.tests import IntegrationTestCase


def _model(**overrides: Any) -> dict:
	doc = {
		"doctype": "Flow Model",
		"title": "Triggers Test Model",
		"model_id": "openai/gpt-4o-mini",
		"enabled": 1,
	}
	doc.update(overrides)
	return doc


def _agent(model_name: str, **overrides: Any) -> dict:
	doc = {
		"doctype": "Flow Agent",
		"title": "Triggers Test Agent",
		"model": model_name,
		"instructions": "Be terse.",
		"enabled": 1,
	}
	doc.update(overrides)
	return doc


def _trigger(agent_name: str, **overrides: Any) -> dict:
	doc = {
		"doctype": "Flow Trigger",
		"title": "Triggers Test Trigger",
		"agent": agent_name,
		"enabled": 1,
		"event": "DocType Event",
		"target_doctype": "ToDo",
		"doc_event": "after_insert",
		"prompt_template": "New {{ doc.doctype }} {{ doc.name }}",
	}
	doc.update(overrides)
	return doc


def _user(email: str, *roles: str) -> str:
	user = frappe.get_doc(
		{
			"doctype": "User",
			"email": email,
			"first_name": email.split("@")[0],
			"send_welcome_email": 0,
			"roles": [{"role": role} for role in roles],
		}
	).insert(ignore_permissions=True)
	return user.name


class _Bag:
	"""Tiny test helper: a doc-shaped object with arbitrary attrs."""

	def __init__(self, **attrs: Any) -> None:
		self.__dict__.update(attrs)


class TestDispatch(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		sync_builtin_tools()
		cls.enterClassContext(patch("frappe.utils.safe_exec.is_safe_exec_enabled", return_value=True))

	def setUp(self):
		self.model = frappe.get_doc(_model()).insert()
		self.agent = frappe.get_doc(_agent(self.model.name)).insert()
		self.trigger = frappe.get_doc(_trigger(self.agent.name)).insert()

	def tearDown(self):
		frappe.db.rollback()

	def test_dispatch_enqueues_matching_triggers_only(self):
		with patch("frappe.enqueue") as enqueue:
			dispatch(_Bag(doctype="ToDo", name="todo-x"), "after_insert")
		enqueue.assert_called_once_with(
			"frappe.flow.triggers.fire",
			enqueue_after_commit=True,
			trigger=self.trigger.name,
			target_doctype="ToDo",
			target_name="todo-x",
			deleted_doc=None,
		)
		with self.assertQueryCount(0), patch("frappe.enqueue") as enqueue:
			dispatch(_Bag(doctype="ToDo", name="todo-x"), "after_insert")  # from the cache
		enqueue.assert_called_once()

		for doctype, method in (
			("ToDo", "before_save"),  # not a doc event
			("ToDo", "on_submit"),  # another event
			("User", "after_insert"),  # another DocType
			("Flow Run", "after_insert"),  # Flow's own DocTypes
		):
			with self.subTest(doctype=doctype, method=method), patch("frappe.enqueue") as enqueue:
				dispatch(_Bag(doctype=doctype, name="x"), method)
				enqueue.assert_not_called()

		self.trigger.enabled = 0
		self.trigger.save()
		with patch("frappe.enqueue") as enqueue:
			dispatch(_Bag(doctype="ToDo", name="todo-x"), "after_insert")
		enqueue.assert_not_called()

		frappe.get_doc(_trigger(self.agent.name, title="Second Triggers Test Trigger")).insert()
		with patch("frappe.enqueue") as enqueue:
			dispatch(_Bag(doctype="ToDo", name="todo-x"), "after_insert")
		enqueue.assert_called_once()

		frappe.db.rollback()  # neither trigger was committed
		with patch("frappe.enqueue") as enqueue:
			dispatch(_Bag(doctype="ToDo", name="todo-x"), "after_insert")
		enqueue.assert_not_called()

	def test_dispatch_skips_what_the_run_user_cannot_read_and_leaves_the_condition_to_the_job(self):
		reader = _user("dispatch-reader@example.com", FLOW_USER_ROLE)
		frappe.db.set_value("Flow Trigger", self.trigger.name, {"run_as": reader, "condition": "False"})
		theirs = frappe.get_doc({"doctype": "ToDo", "description": "theirs", "allocated_to": reader}).insert()
		not_theirs = frappe.get_doc({"doctype": "ToDo", "description": "not theirs"}).insert()

		for doc, fires in ((theirs, True), (not_theirs, False)):
			with self.subTest(doc=doc.description), patch("frappe.enqueue") as enqueue:
				dispatch(doc, "after_insert")
				self.assertEqual(enqueue.call_count, int(fires))


class TestDispatchScheduled(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		sync_builtin_tools()

	def setUp(self):
		self.model = frappe.get_doc(_model()).insert()
		self.agent = frappe.get_doc(_agent(self.model.name)).insert()
		self.trigger = frappe.get_doc(
			_trigger(
				self.agent.name,
				event="Scheduled",
				target_doctype=None,
				doc_event=None,
				cron_expression="* * * * *",
				prompt_template="run",
			)
		).insert()

	def tearDown(self):
		frappe.db.rollback()

	def test_dispatch_scheduled_fires_triggers_that_are_due(self):
		now = frappe.utils.now_datetime()
		past = now - timedelta(minutes=5)
		for case, values, fires in (
			("overdue", {"last_fired_at": past}, True),
			(
				"never fired, due since creation",
				{"last_fired_at": None, "creation": now - timedelta(hours=2)},
				True,
			),
			("next run ahead", {"last_fired_at": now + timedelta(minutes=5)}, False),
			("disabled", {"last_fired_at": past, "enabled": 0}, False),
		):
			with self.subTest(case):
				frappe.db.set_value("Flow Trigger", self.trigger.name, values, update_modified=False)
				with patch("frappe.enqueue") as enqueue:
					dispatch_scheduled()
				if fires:
					enqueue.assert_called_once_with("frappe.flow.triggers.fire", trigger=self.trigger.name)
					last_fired_at = frappe.db.get_value("Flow Trigger", self.trigger.name, "last_fired_at")
					self.assertGreater(last_fired_at, past)
				else:
					enqueue.assert_not_called()


class TestFire(IntegrationTestCase):
	"""fire() runs the agent on the flow server, here a scripted one."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		sync_builtin_tools()
		cls.enterClassContext(patch("frappe.utils.safe_exec.is_safe_exec_enabled", return_value=True))

	def setUp(self):
		self.enterContext(patch.dict(frappe.local.conf, {"flow_server_secret": "site-token"}))
		self.enterContext(patch("frappe.flow.lib.model.resolve_provider_credentials", return_value={}))
		self.daemon = FakeDaemon()
		self.enterContext(patch.object(DaemonClient, "for_site", return_value=self.daemon))
		self.model = frappe.get_doc(_model()).insert()
		self.agent = frappe.get_doc(_agent(self.model.name)).insert()
		self.trigger = frappe.get_doc(_trigger(self.agent.name)).insert()

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()

	def turns(self):
		return [call for call in self.daemon.calls if call[0] == "run"]

	def test_fire_runs_the_agent_with_the_target_as_its_reference(self):
		todo = frappe.get_doc({"doctype": "ToDo", "description": "fire test"}).insert()

		run = frappe.get_doc(
			"Flow Run", fire(self.trigger.name, target_doctype="ToDo", target_name=todo.name)
		)

		self.assertEqual(
			(run.source, run.trigger, run.status, run.output), ("Trigger", self.trigger.name, "Running", None)
		)
		self.assertEqual((run.reference_doctype, run.reference_name), ("ToDo", todo.name))
		self.assertIn(f"ToDo {todo.name}", run.input)
		session = frappe.get_doc("Flow Session", run.session)
		self.assertEqual((session.agent, session.source), (self.agent.name, "Trigger"))
		# every trigger session runs unattended, so it cannot stop for human approval
		self.assertEqual(session.approval_mode, "Auto-approve")
		self.assertEqual(self.daemon.configs[run.session]["approval_mode"], "auto_approve")
		self.assertEqual(self.turns(), [("run", session.name, run.input)])

		# a scheduled trigger has no target
		scheduled = frappe.get_doc(
			_trigger(
				self.agent.name,
				title="Scheduled Trigger Test",
				event="Scheduled",
				target_doctype=None,
				doc_event=None,
				cron_expression="0 9 * * 5",
				prompt_template="weekly run at {{ now }}",
			)
		).insert()

		run = frappe.get_doc("Flow Run", fire(scheduled.name))

		self.assertEqual((run.status, run.trigger), ("Running", scheduled.name))
		self.assertIsNone(run.reference_doctype)
		self.assertIsNone(run.reference_name)

		# a deletion trigger gets the record's last state, since the job runs after it is gone
		deletion = frappe.get_doc(
			_trigger(
				self.agent.name,
				title="Deletion Trigger Test",
				doc_event="on_trash",
				prompt_template="Deleted {{ doc.name }}: {{ doc.description }}",
			)
		).insert()
		gone = frappe.get_doc({"doctype": "ToDo", "description": "delete me"}).insert()
		with patch("frappe.enqueue") as enqueue:
			gone.delete()
		(job,) = [
			call.kwargs for call in enqueue.call_args_list if call.args == ("frappe.flow.triggers.fire",)
		]
		job.pop("enqueue_after_commit")

		run = frappe.get_doc("Flow Run", fire(**job))

		self.assertEqual((run.status, run.trigger), ("Running", deletion.name))
		self.assertIn(f"Deleted {gone.name}: delete me", run.input)
		self.assertIsNone(run.reference_name)

	def test_fire_runs_as_run_as_else_the_owner_not_the_triggering_user(self):
		# Helpdesk scenario: a low-privilege user (no Flow Agent access) fires the trigger by
		# creating a doc; the agent must still run, with the trigger's authority.
		owner = _user("trigger-owner@example.com", "System Manager", FLOW_USER_ROLE)
		service = _user("trigger-service@example.com", "System Manager", FLOW_USER_ROLE)
		customer = _user("trigger-customer@example.com")
		frappe.db.set_value("Flow Trigger", self.trigger.name, "owner", owner)
		todo = frappe.get_doc({"doctype": "ToDo", "description": "help me"}).insert()

		for run_as, account in ((None, owner), (service, service)):
			with self.subTest(run_as=run_as):
				frappe.db.set_value("Flow Trigger", self.trigger.name, "run_as", run_as)
				frappe.set_user(customer)
				run_name = fire(self.trigger.name, target_doctype="ToDo", target_name=todo.name)
				self.assertEqual(frappe.session.user, customer)  # restored afterward
				frappe.set_user("Administrator")

				run = frappe.get_doc("Flow Run", run_name)
				self.assertEqual((run.status, run.owner), ("Running", account))
				self.assertEqual(frappe.get_doc("Flow Session", run.session).owner, account)
				self.assertEqual(self.daemon.configs[run.session]["user_context"]["user"], account)

	def test_a_flow_users_own_trigger_keeps_its_session_from_system_managers(self):
		from frappe.flow.lib.session import LogRecorder
		from frappe.patches.v17_0.keep_flow_user_trigger_sessions_private import execute

		member = _user("trigger-member@example.com", FLOW_USER_ROLE)
		manager = _user("trigger-manager@example.com", "System Manager", FLOW_USER_ROLE)
		viewer = _user("trigger-viewer@example.com", "System Manager")
		# open to managers unless a Flow User's trigger ran as them
		cases = (
			(member, member, False),
			(member, manager, True),
			(manager, None, True),
			(manager, member, True),
		)
		triggers, runs = [], {}
		for owner, run_as, seen in cases:
			trigger = frappe.get_doc(
				_trigger(
					self.agent.name,
					title=f"Owned Trigger {len(runs)}",
					event="Scheduled",
					target_doctype=None,
					doc_event=None,
					cron_expression="0 9 * * 5",
					prompt_template="weekly",
				)
			).insert()
			trigger.db_set({"owner": owner, "run_as": run_as})
			triggers.append(trigger)
			runs[fire(trigger.name)] = seen

		def check():
			for name, seen in runs.items():
				run = frappe.get_doc("Flow Run", name)
				for doc in (run, frappe.get_doc("Flow Session", run.session)):
					with self.subTest(doc.doctype, owner=doc.owner, seen=seen):
						self.assertTrue(frappe.has_permission(doc.doctype, "read", doc, user=doc.owner))
						self.assertEqual(frappe.has_permission(doc.doctype, "read", doc, user=viewer), seen)
						listed = frappe.get_list(doc.doctype, filters={"name": doc.name}, user=viewer)
						self.assertEqual(bool(listed), seen)

		check()
		# its owner cannot hide a session a manager's trigger started
		shown = frappe.get_doc("Flow Session", {"owner": member, "personal_trigger": 0})
		shown.personal_trigger = 1
		self.assertRaises(frappe.CannotChangeConstantError, shown.save)

		frappe.db.set_value("Flow Session", {"owner": ("in", (member, manager))}, "personal_trigger", 0)
		execute()
		check()

		# a run the log recorder adds stays with its session
		for name, seen in runs.items():
			session = frappe.get_doc("Flow Session", frappe.db.get_value("Flow Run", name, "session"))
			frappe.db.set_value("Flow Run", name, "status", "Completed")
			added = LogRecorder(session)._find_or_create_run()
			self.assertEqual(frappe.has_permission("Flow Run", "read", added, user=viewer), seen)

		for trigger in triggers:
			trigger.delete()
		frappe.get_doc(_trigger(self.agent.name, title=triggers[0].name)).insert()
		check()

	def test_fire_skips_without_running_the_agent(self):
		todo = frappe.get_doc({"doctype": "ToDo", "description": "open", "status": "Open"}).insert()
		for case, values, target in (
			("disabled", {"enabled": 0}, todo.name),
			("target gone", {"enabled": 1}, "does-not-exist"),
			("condition false, rechecked after load", {"condition": "doc.status == 'Closed'"}, todo.name),
			(
				"the run user cannot read the target",
				{"condition": None, "run_as": _user("fire-reader@example.com", FLOW_USER_ROLE)},
				todo.name,
			),
		):
			with self.subTest(case):
				frappe.db.set_value("Flow Trigger", self.trigger.name, values)
				self.assertIsNone(fire(self.trigger.name, target_doctype="ToDo", target_name=target))
				self.assertEqual(self.turns(), [])

	def test_the_condition_and_template_see_only_the_docs_fields(self):
		from jinja2.exceptions import UndefinedError

		from frappe.flow.triggers.triggers import _eval_condition, _Fields

		fields = _Fields(name="x", items=[frappe._dict(qty=2), frappe._dict(qty=3)])
		self.assertEqual(fields.items[1].qty, 3)  # a field, not dict.items
		self.assertTrue(_eval_condition("len(doc.items) == 2 and doc.items[0].qty == 2", fields))
		self.assertTrue(_eval_condition("not utils.pdf_to_base64 and not utils.map_trackers", fields))

		todo = frappe.get_doc({"doctype": "ToDo", "description": "template test"}).insert()
		for template in ("{{ frappe.db.get_value('User', 'Administrator', 'name') }}", "{{ doc.save() }}"):
			with self.subTest(template):
				frappe.db.set_value("Flow Trigger", self.trigger.name, "prompt_template", template)
				with self.assertRaises(UndefinedError):
					fire(self.trigger.name, target_doctype="ToDo", target_name=todo.name)

		frappe.db.set_value(
			"Flow Trigger",
			self.trigger.name,
			{
				"condition": "doc.setdefault('extra', 'added') and True",
				"prompt_template": "[{{ doc.extra }}]",
			},
		)
		run = frappe.get_doc(
			"Flow Run", fire(self.trigger.name, target_doctype="ToDo", target_name=todo.name)
		)
		self.assertEqual(run.input, "[]")

	def test_the_prompt_leaves_out_fields_the_run_user_cannot_read(self):
		from frappe.custom.doctype.property_setter.property_setter import make_property_setter

		make_property_setter("ToDo", "description", "permlevel", 1, "Int")
		self.addCleanup(frappe.clear_cache, doctype="ToDo")
		reader = _user("fire-fields@example.com", FLOW_USER_ROLE)
		todo = frappe.get_doc({"doctype": "ToDo", "description": "secret note", "allocated_to": reader})
		todo.insert()
		frappe.db.set_value(
			"Flow Trigger",
			self.trigger.name,
			{"run_as": reader, "prompt_template": "{{ doc.name }}: {{ doc.description }}"},
		)

		run = frappe.get_doc(
			"Flow Run", fire(self.trigger.name, target_doctype="ToDo", target_name=todo.name)
		)
		self.assertIn(todo.name, run.input)
		self.assertNotIn("secret note", run.input)
		self.assertNotIn("None", run.input)  # a hidden field prints blank


RUNNER = "trigger-runner@example.com"


def shipped_triggers() -> list[Trigger]:
	"""What an app's `flow_triggers` entry returns."""
	return [
		Trigger(
			title="Research new todo",
			agent="Researcher",
			doctype="ToDo",
			doc_event="after_insert",
			condition="doc.status == 'Open'",
			prompt="Look into {{ doc.name }}.",
			run_as=RUNNER,
		),
		Trigger(title="Morning summary", agent="Summariser", cron="0 8 * * 1-5", prompt="Summarise."),
	]


def reshipped_triggers() -> list[Trigger]:
	"""The same app after an update: one trigger changed, the other dropped."""
	return [
		Trigger(
			title="Research new todo",
			agent="Researcher",
			doctype="ToDo",
			doc_event="on_update",
			prompt="Look again at {{ doc.name }}.",
			run_as=RUNNER,
		)
	]


def broken_triggers() -> list[Trigger]:
	"""Triggers an app defines wrongly, and one it defines right."""
	return [
		Trigger(
			title="Nobody runs it",
			agent="Researcher",
			cron="0 8 * * *",
			prompt="x",
			run_as="nobody@example.com",
		),
		Trigger(
			title="Both",
			agent="Researcher",
			doctype="ToDo",
			doc_event="after_insert",
			cron="0 8 * * *",
			prompt="x",
		),
		Trigger(
			title="Research new todo",
			agent="Researcher",
			doctype="ToDo",
			doc_event="after_insert",
			prompt="x",
		),
	]


def duplicated_triggers() -> list[Trigger]:
	"""Two triggers an app gives one title."""
	return [
		Trigger(title="Daily", agent="Researcher", cron="0 8 * * *", prompt="First."),
		Trigger(title="Daily", agent="Researcher", cron="0 9 * * *", prompt="Second."),
	]


def failing_triggers() -> list[Trigger]:
	"""An entry that fails before it returns any trigger."""
	raise frappe.ValidationError("No triggers today.")


class TestShippedTriggers(IntegrationTestCase):
	"""Triggers apps ship through the `flow_triggers` hook."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		sync_builtin_tools()

	def setUp(self):
		self.model = frappe.get_doc(_model()).insert()
		Agent(name="Researcher", model=self.model.name, instructions="Research.").sync()
		self.runner = _user(RUNNER, FLOW_USER_ROLE)
		self.started = frappe.utils.now()

	def tearDown(self):
		frappe.db.rollback()

	def hooked(self, *functions: str):
		"""`flow_triggers` lists these functions of this module."""
		get_hooks = frappe.get_hooks

		def hooks(name=None, *args, **kwargs):
			if name == "flow_triggers":
				return [f"{__name__}.{function}" for function in functions]
			return get_hooks(name, *args, **kwargs)

		return patch("frappe.get_hooks", side_effect=hooks)

	def test_run_as_takes_the_users_email(self):
		from frappe.core.doctype.user.test_user import test_user

		with test_user(roles=[FLOW_USER_ROLE], generated_id=True, first_name="Runner") as user:
			Trigger(
				title="By email", agent="Researcher", cron="0 8 * * *", prompt="x", run_as=user.email
			).sync()
			self.assertEqual(frappe.db.get_value("Flow Trigger", "frappe/By email", "run_as"), user.name)

	def test_names_are_the_apps_own_unless_named_with_their_app(self):
		trigger = Trigger(title="Daily", agent="Researcher", cron="0 8 * * *", prompt="x")
		self.assertEqual((trigger.name, trigger.agent), ("frappe/Daily", "frappe/Researcher"))
		trigger = Trigger(title="Daily", agent=ASSISTANT_AGENT_NAME, cron="0 8 * * *", prompt="x")
		self.assertEqual(trigger.agent, ASSISTANT_AGENT_NAME)

	def test_a_shipped_trigger_arrives_switched_on_and_only_its_switch_changes(self):
		with self.hooked("shipped_triggers"):
			sync_triggers()
		doc = frappe.get_doc("Flow Trigger", "frappe/Research new todo")
		self.assertEqual(
			(doc.agent, doc.app, doc.is_system_generated, doc.enabled, doc.run_as, doc.doc_event),
			("frappe/Researcher", "frappe", 1, 1, self.runner, "after_insert"),
		)

		# switching off works even once its user is gone
		frappe.db.set_value("User", self.runner, "enabled", 0)
		doc.enabled = 0
		doc.save()
		for field, value in (("run_as", None), ("prompt_template", "Mine now.")):
			with self.subTest(field):
				doc.set(field, value)
				self.assertRaisesRegex(frappe.ValidationError, "Cannot change", doc.save)
				doc.reload()
		self.assertRaisesRegex(
			frappe.ValidationError, "Cannot delete", frappe.delete_doc, "Flow Trigger", doc.name
		)

		# an update rewrites the definition, keeps the site's switch, and drops what it no longer ships
		with self.hooked("reshipped_triggers"):
			sync_triggers()
		doc.reload()
		self.assertEqual(
			(doc.doc_event, doc.condition, doc.prompt_template, doc.enabled),
			("on_update", None, "Look again at {{ doc.name }}.", 0),
		)

		frappe.db.set_value("Flow Trigger", doc.name, {"app": None, "is_system_generated": 0})
		with self.hooked("reshipped_triggers"):
			sync_triggers()
		doc.reload()
		self.assertEqual((doc.app, doc.is_system_generated, doc.enabled), ("frappe", 1, 0))

	def test_a_trigger_waits_for_its_agent(self):
		with self.hooked("shipped_triggers"):
			sync_triggers()
			self.assertFalse(frappe.db.exists("Flow Trigger", "frappe/Morning summary"))

			Agent(name="Summariser", model=self.model.name, instructions="Summarise.").sync()
			sync_triggers()
		doc = frappe.get_doc("Flow Trigger", "frappe/Morning summary")
		self.assertEqual(
			(doc.event, doc.cron_expression, doc.run_as),
			("Scheduled", "0 8 * * 1-5", "Administrator"),
		)

		session = frappe.get_doc({"doctype": "Flow Session", "agent": doc.agent, "title": "x"}).insert()
		run = frappe.get_doc(
			{"doctype": "Flow Run", "source": "Trigger", "session": session.name, "trigger": doc.name}
		).insert(ignore_permissions=True)
		with self.hooked("reshipped_triggers"):
			sync_triggers()
		self.assertFalse(frappe.db.exists("Flow Trigger", "frappe/Morning summary"))
		# its runs stay, and can still be saved
		run.reload()
		self.assertIsNone(run.trigger)
		run.save(ignore_permissions=True)

	def test_migrate_skips_a_trigger_it_cannot_write(self):
		with self.hooked("broken_triggers", "duplicated_triggers"):
			sync_triggers()
		self.assertEqual(frappe.db.get_value("Flow Trigger", "frappe/Daily", "prompt_template"), "First.")
		self.assertTrue(frappe.db.exists("Flow Trigger", "frappe/Research new todo"))
		self.assertFalse(frappe.db.exists("Flow Trigger", "frappe/Both"))
		self.assertFalse(frappe.db.exists("Flow Trigger", "frappe/Nobody runs it"))

		# an entry that fails keeps what its app shipped before
		with self.hooked("failing_triggers"):
			sync_triggers()
		self.assertTrue(frappe.db.exists("Flow Trigger", "frappe/Research new todo"))

		titles = (
			"Flow Trigger frappe/Both skipped",
			"Flow Trigger frappe/Daily skipped",
			"Flow Trigger frappe/Nobody runs it skipped",
			f"Flow Triggers of {__name__}.failing_triggers skipped",
		)
		self.assertEqual(
			sorted(
				frappe.get_all(
					"Error Log",
					{"method": ["in", titles], "creation": [">=", self.started]},
					["method", "error"],
					as_list=True,
				)
			),
			[
				(
					"Flow Trigger frappe/Both skipped",
					"Flow Trigger frappe/Both needs a doctype or a cron, not both.",
				),
				(
					"Flow Trigger frappe/Daily skipped",
					"Flow Trigger frappe/Daily is declared more than once.",
				),
				("Flow Trigger frappe/Nobody runs it skipped", "Could not find Run As: nobody@example.com"),
				(f"Flow Triggers of {__name__}.failing_triggers skipped", "No triggers today."),
			],
		)

	def test_the_site_cannot_take_an_apps_name_or_flag(self):
		agent = "frappe/Researcher"
		self.assertRaisesRegex(
			frappe.ValidationError,
			"cannot contain /",
			frappe.get_doc(_trigger(agent, title="crm/Mine")).insert,
		)
		self.assertRaisesRegex(
			frappe.ValidationError,
			"Only an app",
			frappe.get_doc(_trigger(agent, is_system_generated=1)).insert,
		)

	def test_the_patch_renames_the_sites_triggers_named_like_an_apps(self):
		from frappe.patches.v17_0.free_app_names_from_site_flow_triggers import execute

		for name in ("crm/Mine", "crm-Mine"):
			doc = frappe.get_doc(_trigger("frappe/Researcher", title=name))
			doc.name = name
			doc.db_insert()

		execute()
		self.assertFalse(frappe.db.exists("Flow Trigger", "crm/Mine"))
		self.assertEqual(frappe.db.get_value("Flow Trigger", "crm-Mine-2", "title"), "crm-Mine-2")
