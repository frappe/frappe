# Copyright (c) 2026, Frappe Technologies and contributors
# License: MIT. See LICENSE

import base64
import json
import time
from unittest.mock import patch

import frappe
from frappe.flow.api import api
from frappe.flow.daemon.callback import (
	JOB_TIMEOUT,
	START_WITHIN,
	callback,
	confirm_title,
	run_background_tool,
)
from frappe.flow.daemon.client import DaemonClient, DaemonError
from frappe.flow.lib.tool import Pending, ToolContext, ToolImage, tool
from frappe.flow.memory import store as memory_store
from frappe.flow.tests.test_fake_daemon import FakeDaemon, turn
from frappe.flow.tools.builtins import SCREEN_EVENT, SCREEN_TIMEOUT, sync_builtin_tools
from frappe.tests import IntegrationTestCase
from frappe.utils import get_user_by_email, set_request

SECRET = "callback-secret"
OWNER = "callback-owner@example.com"
MODULE = "frappe.flow.tests.test_daemon_callback"
BOOM = "def main(reason: str) -> str:\n\traise ValueError(reason)\n"
WHOAMI = "def main() -> str:\n\treturn frappe.session.user\n"


def ended(run):
	"""An on_complete the tests patch."""


@tool
def whoami(*, ctx: ToolContext) -> str:
	"""The user this tool runs as."""
	return frappe.session.user


@tool
def write_then_fail(*, ctx: ToolContext) -> None:
	"""Inserts a ToDo and queues work for after commit, as a webhook does, then raises."""
	frappe.get_doc({"doctype": "ToDo", "description": "callback-rollback"}).insert(ignore_permissions=True)
	frappe.db.after_commit.add(lambda: frappe.flags.update(after_commit_ran=True))
	raise ValueError("after writing")


@tool(background=lambda args: args.get("slow"))
def maybe_later(slow: bool = False, *, ctx: ToolContext) -> str:
	"""The user this tool runs as; queued only when slow."""
	return frappe.session.user


@tool
def later(*, ctx: ToolContext) -> Pending:
	"""Answers under the call's token later."""
	frappe.flags.later_token = ctx.result_token
	return Pending(timeout=7)


@tool
def scans(*, ctx: ToolContext) -> list[ToolImage]:
	"""Two scanned pages."""
	return [ToolImage("page-1.png", b"first"), ToolImage("page-2.png", b"second")]


@tool
def callback_context(*, ctx: ToolContext) -> dict:
	"""Return the trusted identity Flow supplied for this callback."""
	return {"session": ctx.session_id, "agent": ctx.agent, "user": ctx.user}


class TestToolCallback(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		cls.enterClassContext(patch("frappe.utils.safe_exec.is_safe_exec_enabled", return_value=True))
		super().setUpClass()

	def setUp(self):
		self.enterContext(patch.object(frappe.db, "commit"))  # a tool call commits
		sync_builtin_tools()
		self.enterContext(patch.dict(frappe.local.conf, {"flow_server_secret": SECRET}))
		if not (owner := get_user_by_email(OWNER)):
			owner = (
				frappe.get_doc(
					{"doctype": "User", "email": OWNER, "first_name": "Callback", "send_welcome_email": 0}
				)
				.insert(ignore_permissions=True)
				.name
			)
		self.owner = owner
		for slug in ("whoami", "maybe_later", "write_then_fail", "callback_context", "later", "scans"):
			self.flow_tool(slug, type="Imported", import_path=f"{MODULE}.{slug}")
		self.flow_tool("boom", type="Script", code=BOOM)
		self.flow_tool("whoami_later", type="Script", code=WHOAMI, background=1)
		model = frappe.get_doc(
			{
				"doctype": "Flow Model",
				"title": "Callback Model",
				"model_id": "openai/gpt-4o-mini",
				"enabled": 1,
			}
		).insert()
		attached = (
			"frappe/read_records",
			"frappe/delete",
			"frappe/run_action",
			"frappe/call_api",
			"frappe/execute",
			"frappe/update_memory",
			"frappe/search_attachments",
			"frappe/read_attachment",
			"frappe/read_screen",
			"whoami",
			"whoami_later",
			"maybe_later",
			"write_then_fail",
			"callback_context",
			"later",
			"scans",
			"boom",
		)
		self.agent = frappe.get_doc(
			{
				"doctype": "Flow Agent",
				"title": "Callback Agent",
				"model": model.name,
				"instructions": "Be terse.",
				"tools": [{"tool": slug} for slug in attached],
				"enabled": 1,
			}
		).insert()
		self.session = frappe.get_doc({"doctype": "Flow Session", "agent": self.agent.name}).insert()
		self.session.db_set("owner", self.owner)

	def tearDown(self):
		frappe.db.rollback()

	def flow_tool(self, slug: str, **fields) -> None:
		doc = {
			"doctype": "Flow Tool",
			"title": slug,
			"slug": slug,
			"description": slug,
			"enabled": 1,
			**fields,
		}
		frappe.get_doc(doc).insert(ignore_permissions=True)

	def call(
		self,
		name: str,
		args: dict | None = None,
		*,
		mode="execute",
		token=SECRET,
		session=None,
		agent=None,
		result_token=None,
	) -> dict:
		"""What the daemon posts. Identity comes from the session, not user_context; `agent` is
		what a sub-agent's context names."""
		context = {"site": frappe.local.site, "user": "Administrator"}
		if agent:
			context["agent"] = agent
		payload = {
			"cmd": "frappe.flow.daemon.callback.callback",  # frappe's API layer adds this to the arguments
			"callback_type": "tool",
			"session_id": session or self.session.name,
			"tool": name,
			"args": args or {},
			"user_context": context,
			"mode": mode,
		}
		if result_token:
			payload["result_token"] = result_token
		headers = {"X-Harness-Token": token} if token is not None else {}
		set_request(method="POST", json=payload, headers=headers)
		try:
			return frappe.call(callback, **payload)
		finally:
			del frappe.local.request

	def call_terminal(self, seq: int, *, token=SECRET) -> dict:
		payload = {
			"callback_type": "run_ended",
			"session_id": self.session.name,
			"terminal_seq": seq,
		}
		set_request(method="POST", json=payload, headers={"X-Harness-Token": token})
		try:
			return frappe.call(callback, **payload)
		finally:
			del frappe.local.request

	def test_a_wrong_or_missing_token_is_401(self):
		self.assertEqual(frappe.AuthenticationError.http_status_code, 401)
		for token in ("wrong", "", None):
			with self.subTest(token=token), self.assertRaises(frappe.AuthenticationError):
				self.call("whoami", token=token)
		with patch.dict(frappe.local.conf, {"flow_server_secret": None}):
			with self.assertRaises(frappe.AuthenticationError):
				self.call("whoami")

	def test_tools_run_as_the_sessions_owner_with_their_permissions(self):
		self.assertEqual(self.call("whoami"), {"content": self.owner, "is_error": False})
		self.assertEqual(frappe.session.user, "Administrator")
		result = self.call("callback_context")
		self.assertFalse(result["is_error"])
		self.assertEqual(
			json.loads(result["content"]),
			{"session": self.session.name, "agent": self.agent.name, "user": self.owner},
		)
		# last: a failing tool rolls the whole transaction back
		result = self.call("read_records", {"doctype": "Error Log"})
		self.assertTrue(result["is_error"])
		self.assertIn("Permission", result["content"])
		self.assertEqual(frappe.session.user, "Administrator")

	def test_the_terminal_callback_syncs_once_as_the_session_owner(self):
		daemon = FakeDaemon(rows=turn(1, "daemon-run", "hello"))
		frappe.set_user("Guest")
		try:
			with patch.object(DaemonClient, "for_site", return_value=daemon):
				self.assertEqual(self.call_terminal(8), {"synced_through": 8})
				self.assertEqual(self.call_terminal(8), {"synced_through": 8})  # a duplicate delivery
			self.assertEqual(frappe.session.user, "Guest")
		finally:
			frappe.set_user("Administrator")
		run = frappe.get_doc("Flow Run", {"session": self.session.name})
		self.assertEqual(
			(run.owner, run.status, run.daemon_run_id, run.output),
			(self.owner, "Completed", "daemon-run", "done"),
		)
		self.session.reload()
		self.assertEqual(self.session.last_synced_seq, 8)
		self.assertEqual(len(self.session.messages), 4)

	def test_on_complete_is_called_once_as_the_owner_after_the_terminal_sync(self):
		run = frappe.get_doc(
			{
				"doctype": "Flow Run",
				"session": self.session.name,
				"source": "Manual",
				"status": "Running",
				"on_complete": f"{MODULE}.ended",
			}
		).insert()
		calls = []
		daemon = FakeDaemon(rows=turn(1, "daemon-run", "hello"))
		with (
			self.patch_hooks({"flow_on_complete": [f"{MODULE}.ended"]}),
			patch.object(DaemonClient, "for_site", return_value=daemon),
			patch(f"{MODULE}.ended", side_effect=lambda run: calls.append((run.name, frappe.session.user))),
		):
			api.session(self.session.name)  # Administrator opening it records the end, leaves on_complete
			self.assertEqual(calls, [])
			self.call_terminal(8)
			self.call_terminal(8)
		self.assertEqual(calls, [(run.name, self.owner)])

	def test_builtin_tools_are_bound_to_the_calling_session_and_its_owner(self):
		self.addCleanup(memory_store.drop_table)
		run = frappe.get_doc(
			{"doctype": "Flow Run", "session": self.session.name, "source": "Manual", "status": "Running"}
		).insert()
		result = self.call("update_memory", {"content": "Prefers INR.", "scope": "user"})
		self.assertFalse(result["is_error"])
		memory = frappe.get_doc("Flow Agent Memory", json.loads(result["content"])["memory_id"])
		self.assertEqual(
			(memory.agent, memory.scope, memory.user, memory.source_run),
			(self.agent.name, "User", self.owner, run.name),
		)

		frappe.db.set_single_value("Flow Knowledge Settings", "embedding_model", self.agent.model)
		frappe.clear_document_cache("Flow Knowledge Settings", "Flow Knowledge Settings")
		self.addCleanup(frappe.clear_document_cache, "Flow Knowledge Settings", "Flow Knowledge Settings")
		hit = {"attachment": "F1", "content": "refunds within thirty days", "score": 0.9}
		with patch("frappe.flow.knowledge.retriever.retrieve_attachments", return_value=[hit]) as retrieve:
			result = self.call("search_attachments", {"query": "refund"})
		self.assertEqual(retrieve.call_args.kwargs["session"], self.session.name)
		self.assertEqual(
			json.loads(result["content"]),
			[{"file": None, "content": "refunds within thirty days", "score": 0.9}],
		)

		frappe.get_doc(
			{
				"doctype": "File",
				"file_name": "policy.txt",
				"content": "refunds within thirty days",
				"is_private": 1,
				"attached_to_doctype": "Flow Session",
				"attached_to_name": self.session.name,
			}
		).insert(ignore_permissions=True).db_set("owner", self.owner)
		result = self.call("read_attachment", {})
		self.assertEqual([row["file_name"] for row in json.loads(result["content"])], ["policy.txt"])

	def test_calls_are_refused_outside_the_sessions_enabled_owner_agents_and_tools(self):
		child = self.flow_agent("Callback Child", tools=[{"tool": "whoami"}])
		stranger = self.flow_agent("Callback Stranger", tools=[{"tool": "whoami"}])
		self.agent.append("sub_agents", {"agent": child})
		self.agent.save()
		# a sub-agent calls back with its own tools
		self.assertEqual(self.call("whoami", agent=child), {"content": self.owner, "is_error": False})

		# each disabled record stays disabled for the rows after it
		for disable, name, target, error in (
			(None, "whoami", {"session": "nope"}, "Unknown session nope."),
			(None, "create", {}, "Unknown tool create."),
			(None, "read_records", {"agent": child}, "Unknown tool read_records."),
			(None, "whoami", {"agent": stranger}, f"{stranger} is not a sub-agent of {self.agent.name}."),
			(("Flow Tool", "boom"), "boom", {}, "Unknown tool boom."),
			(("Flow Agent", self.agent.name), "whoami", {}, "The session's agent is disabled."),
			(("User", self.owner), "whoami", {}, "The session's owner is disabled."),
		):
			with self.subTest(error):
				if disable:
					frappe.db.set_value(*disable, "enabled", 0)
				self.assertEqual(self.call(name, **target), {"content": error, "is_error": True})

	def flow_agent(self, title: str, **fields) -> str:
		doc = {
			"doctype": "Flow Agent",
			"title": title,
			"model": self.agent.model,
			"instructions": "x",
			**fields,
		}
		return frappe.get_doc(doc).insert().name

	def test_a_raising_script_tools_error_is_its_content_cut_to_size(self):
		self.assertEqual(self.call("boom", {"reason": "x" * 700}), {"content": "x" * 500, "is_error": True})
		self.assertEqual(frappe.session.user, "Administrator")

	def test_a_failed_tools_writes_and_after_commit_work_are_dropped(self):
		frappe.db.after_commit.reset()  # leave only this call's work queued
		self.addCleanup(frappe.flags.pop, "after_commit_ran", None)
		self.assertEqual(self.call("write_then_fail"), {"content": "after writing", "is_error": True})
		self.assertFalse(frappe.db.exists("ToDo", {"description": "callback-rollback"}))
		frappe.db.after_commit.run()
		self.assertFalse(frappe.flags.after_commit_ran)

	def test_a_tools_after_commit_work_runs_as_the_sessions_owner(self):
		frappe.db.after_commit.reset()
		users = []

		def dispatch(*args):
			frappe.db.after_commit.add(lambda: users.append(frappe.session.user))
			return {"content": "queued", "is_error": False}

		with (
			patch("frappe.flow.daemon.callback._dispatch", side_effect=dispatch),
			patch.object(frappe.db, "commit", side_effect=frappe.db.after_commit.run),
		):
			self.call("whoami")
		self.assertEqual(users, [self.owner])
		self.assertEqual(frappe.session.user, "Administrator")

	def test_a_background_tool_is_queued_and_its_job_posts_the_result(self):
		for configured, timeout in ((None, JOB_TIMEOUT), (3600, 3600)):
			with self.subTest(flow_background_tool_timeout=configured):
				with (
					patch.dict(frappe.local.conf, {"flow_background_tool_timeout": configured}),
					patch("frappe.enqueue") as enqueue,
				):
					reply = self.call("whoami_later", result_token="t1")
				self.assertTrue(reply.pop("pending"))
				self.assertGreater(reply["timeout"], START_WITHIN + timeout)
				self.assertEqual(enqueue.call_args.args, ("frappe.flow.daemon.callback.run_background_tool",))
				job = enqueue.call_args.kwargs
				self.assertEqual((job.pop("queue"), job.pop("timeout")), ("long", timeout))

		daemon = FakeDaemon()
		with patch.object(DaemonClient, "for_site", return_value=daemon), patch("frappe.db.commit") as commit:
			run_background_tool(**job)
		commit.assert_called_once()
		self.assertEqual(
			daemon.calls,
			[
				("tool_waiting", self.session.name, "t1"),
				("tool_result", self.session.name, "t1", {"content": self.owner, "is_error": False}),
			],
		)

	def test_a_tool_can_choose_the_background_per_call(self):
		inline = {"content": self.owner, "is_error": False}
		with patch("frappe.enqueue") as enqueue:
			self.assertEqual(self.call("maybe_later", {"slow": False}, result_token="t1"), inline)
			enqueue.assert_not_called()
			self.assertTrue(self.call("maybe_later", {"slow": True}, result_token="t2")["pending"])
			enqueue.assert_called_once()
			# the job itself passes no token, so it runs the tool
			self.assertEqual(self.call("maybe_later", {"slow": True}), inline)

	def test_a_tool_may_answer_later_under_the_calls_token(self):
		with patch("frappe.enqueue") as enqueue:
			self.assertEqual(self.call("later", result_token="t1"), {"pending": True, "timeout": 7})
		enqueue.assert_not_called()
		self.assertEqual(frappe.flags.later_token, "t1")

	def test_a_tool_shows_the_model_images(self):
		images = [
			{"name": "page-1.png", "data": base64.b64encode(b"first").decode()},
			{"name": "page-2.png", "data": base64.b64encode(b"second").decode()},
		]
		self.assertEqual(self.call("scans"), {"content": "", "images": images, "is_error": False})

	def test_a_tool_sends_only_the_images_the_flow_server_stores(self):
		first = {"name": "page-1.png", "data": base64.b64encode(b"first").decode()}
		for limit, value in (("MAX_ATTACHMENTS_PER_MESSAGE", 1), ("MAX_SOURCE_BYTES", 5)):
			with self.subTest(limit), patch(f"flow_harness.session.attachments.{limit}", value):
				answer = self.call("scans")
				self.assertEqual(answer["images"], [first])
				self.assertIn("1 of 2 images not shown", answer["content"])

	def test_read_screen_asks_the_owners_panel_and_waits_for_its_answer(self):
		with patch("frappe.publish_realtime") as publish:
			reply = self.call("read_screen", result_token="t2")
		self.assertEqual(reply, {"pending": True, "timeout": SCREEN_TIMEOUT})
		publish.assert_called_once_with(
			SCREEN_EVENT, {"session": self.session.name, "token": "t2"}, user=self.owner
		)
		with patch("frappe.publish_realtime") as publish:
			self.assertTrue(self.call("read_screen")["is_error"])
		publish.assert_not_called()

	def test_a_job_skips_the_tool_once_its_run_stopped_waiting_or_it_waited_too_long(self):
		stopped, late = FakeDaemon(), FakeDaemon()
		stopped.waiting = False
		args = (self.session.name, "whoami_later", {}, {}, "t1")
		with patch("frappe.flow.daemon.callback.tool_callback") as tool_callback, patch("frappe.db.commit"):
			with patch.object(DaemonClient, "for_site", return_value=stopped):
				run_background_tool(*args, start_by=time.time() + 60)
			with patch.object(DaemonClient, "for_site", return_value=late):
				run_background_tool(*args, start_by=time.time() - 1)
		tool_callback.assert_not_called()
		self.assertEqual(stopped.calls, [("tool_waiting", self.session.name, "t1")])
		[(verb, session, token, result)] = late.calls
		self.assertEqual((verb, session, token), ("tool_result", self.session.name, "t1"))
		self.assertTrue(result["is_error"])
		self.assertIn("waited too long", result["content"])

	def test_a_failed_result_delivery_is_retried_then_raised(self):
		daemon = FakeDaemon()
		args = (self.session.name, "whoami_later", {}, {}, "t1")
		with (
			patch.object(DaemonClient, "for_site", return_value=daemon),
			patch("frappe.db.commit"),
			patch("time.sleep") as sleep,
		):
			down = DaemonError(None, "down")
			with patch.object(daemon, "tool_result", side_effect=[down, {"delivered": True}]) as post:
				run_background_tool(*args, start_by=time.time() + 60)
			self.assertEqual(post.call_count, 2)
			with patch.object(daemon, "tool_result", side_effect=down), self.assertRaises(DaemonError):
				run_background_tool(*args, start_by=time.time() + 60)
		self.assertEqual([call.args[0] for call in sleep.call_args_list], [0, 1, 0, 1, 5])

	def test_confirm_mode_answers_that_a_read_needs_no_card_and_runs_nothing(self):
		creates = 'create("ToDo", [{"description": "ran at confirm"}])'
		reads = {
			"run_action": {
				"doctype": "",
				"names": [],
				"action": "frappe.flow.tests.test_ai_builtins.read_only_whoami",
			},
			"execute": {"code": creates, "description": "Look", "read_only": True},
		}
		for name, args in reads.items():
			with self.subTest(name):
				self.assertEqual(self.call(name, args, mode="confirm"), {"requires_confirmation": False})
		asks = {
			"run_action": {"doctype": "", "names": [], "action": "frappe.client.set_value"},
			"execute": {"code": creates, "description": "Look"},
		}
		for name, args in asks.items():
			with self.subTest(name):
				self.assertIn("prompt", self.call(name, args, mode="confirm"))
		self.assertFalse(frappe.db.exists("ToDo", {"description": "ran at confirm"}))

	def test_a_function_card_names_its_record_by_title_the_user_may_read(self):
		def todo(description, assigned_by):
			return frappe.get_doc(
				{"doctype": "ToDo", "description": description, "assigned_by": assigned_by}
			).insert(ignore_permissions=True)

		mine = todo("<p>Call the courier about the delayed Pune shipment</p>", self.owner)
		hidden = todo("Someone else's task", "Administrator")
		for record, shown in (
			(mine, "Call the courier about the delayed Pune shipment"),
			(hidden, hidden.name),
		):
			with self.subTest(shown):
				args = {"doctype": "ToDo", "name": record.name, "assign_to": ["Administrator"]}
				prompt = self.call(
					"run_action",
					{"doctype": "", "names": [], "action": "frappe.desk.form.assign_to.add", "args": args},
					mode="confirm",
				)["prompt"]
				self.assertEqual(prompt, f"Assign To: Add\nToDo: {shown}\nAssign To: Administrator")

	def test_a_set_value_card_names_the_field_by_label_with_its_formatted_value(self):
		todo = frappe.get_doc(
			{"doctype": "ToDo", "description": "Renew the Delhivery contract", "assigned_by": self.owner}
		).insert(ignore_permissions=True)
		cases = (
			({"fieldname": "priority", "value": "High"}, "Priority: High"),
			(
				{"fieldname": {"date": "2026-11-05", "priority": "Low"}},
				f"Due Date: {frappe.utils.formatdate('2026-11-05')}\nPriority: Low",
			),
		)
		for values, shown in cases:
			with self.subTest(shown):
				args = {"doctype": "ToDo", "name": todo.name, **values}
				prompt = self.call(
					"run_action",
					{"doctype": "", "names": [], "action": "frappe.client.set_value", "args": args},
					mode="confirm",
				)["prompt"]
				self.assertEqual(prompt, f"Client: Set Value\nToDo: Renew the Delhivery contract\n{shown}")

	def test_confirm_mode_prompts_a_title_line_then_the_tools_own_summary(self):
		prompt = self.call("delete", {"doctype": "ToDo", "names": ["a", "b"]}, mode="confirm")["prompt"]
		self.assertEqual(prompt, "Delete 2 ToDo records\nDelete 2 ToDo: a, b")
		prompt = self.call("execute", {"code": "result = 1", "description": "Count things"}, mode="confirm")
		self.assertEqual(prompt["prompt"], "Count things\nCount things")
		prompt = self.call(
			"run_action",
			{
				"doctype": "",
				"names": [],
				"action": "frappe.desk.form.assign_to.add",
				"args": {"assign_to": ["a"]},
			},
			mode="confirm",
		)["prompt"]
		self.assertEqual(prompt, "Assign To: Add\nAssign To: a")
		prompt = self.call(
			"call_api",
			{"method": "frappe.desk.form.assign_to.add", "args": {"assign_to": ["a"]}},
			mode="confirm",
		)["prompt"]
		self.assertEqual(prompt, "Assign To: Add\nAssign To: a")
		prompt = self.call("boom", {"reason": "x"}, mode="confirm")["prompt"]
		self.assertEqual(prompt, 'Boom\n{\n  "reason": "x"\n}')

		cases = [
			("create", {"doctype": "ToDo", "records": [{}, {}, {}]}, "Create 3 ToDo records"),
			("create", {"doctype": "ToDo", "records": []}, "Create 0 ToDo records"),
			("update", {"doctype": "ToDo", "names": ["a"]}, "Update 1 ToDo record"),
			("delete", {"doctype": "ToDo", "names": ["a", "b"]}, "Delete 2 ToDo records"),
			("delete", {"doctype": "ToDo"}, "Delete 1 ToDo record"),
			(
				"run_action",
				{"doctype": "Sales Order", "names": ["a", "b"], "action": "submit"},
				'Run "Submit" on 2 Sales Order',
			),
			("run_action", {"action": "send_sms"}, 'Run "Send sms" on records'),
			("run_action", {"action": "erpnext.selling.get_sales"}, "Selling: Get Sales"),
			("execute", {"description": "  Count things ", "code": ""}, "Count things"),
			("execute", {"code": "x"}, "Run Python code"),
			("create", {"records": []}, "Create"),
			("send_email", {}, "Send email"),
		]
		for name, args, title in cases:
			with self.subTest(name=name, args=args):
				self.assertEqual(confirm_title(name, args), title)
