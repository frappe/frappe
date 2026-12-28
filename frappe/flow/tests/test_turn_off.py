# Copyright (c) 2026, Frappe Technologies and contributors
# License: MIT. See LICENSE

from importlib import import_module
from pkgutil import walk_packages
from unittest.mock import patch

import frappe
from frappe.flow.daemon.callback import callback
from frappe.flow.daemon.client import DaemonClient, DaemonError
from frappe.flow.knowledge import embedder, ingest
from frappe.flow.lib import model
from frappe.flow.triggers import dispatch, dispatch_scheduled, triggers
from frappe.handler import ping
from frappe.tests import UnitTestCase


class TestTurnOff(UnitTestCase):
	def setUp(self):
		self.enterContext(
			patch.dict(frappe.local.conf, {"flow_server_secret": "secret", "disable_flow": None})
		)

	def turn_off(self):
		frappe.local.conf.disable_flow = 1

	def test_the_site_or_the_bench_turns_flow_off(self):
		for bench, site, off in (
			(None, None, False),
			(0, 0, False),
			(None, 1, True),
			(1, None, True),
			(1, 0, True),
			("True", None, True),
			(None, "true", True),
			("0", "false", False),
		):
			with (
				self.subTest(bench=bench, site=site),
				patch.object(frappe, "get_common_site_config", return_value={"disable_flow": bench}),
				patch.dict(frappe.local.conf, {"disable_flow": site}),
			):
				self.assertEqual(model.is_turned_off(), off)

	def test_flow_does_not_show_as_enabled(self):
		with patch.object(frappe.cache, "get_value", return_value={"ready": True}):
			self.assertTrue(model.is_enabled())
			self.turn_off()
			self.assertFalse(model.is_enabled())

	def test_the_regular_flow_server_client_is_blocked(self):
		DaemonClient.for_site().close()
		self.turn_off()
		with self.assertRaisesRegex(DaemonError, "turned off"):
			DaemonClient.for_site()

	def test_every_flow_api_is_refused(self):
		for module in walk_packages(frappe.flow.__path__, "frappe.flow."):
			if ".test" not in module.name:
				import_module(module.name)
		apis = [fn for fn in frappe.whitelisted if fn.__module__.startswith("frappe.flow.")]
		self.assertIn(callback, apis)  # the flow server's calls, such as running a tool
		for fn in apis:
			frappe.is_whitelisted(fn)
		self.turn_off()
		frappe.is_whitelisted(ping)
		for fn in apis:
			with self.subTest(api=f"{fn.__module__}.{fn.__qualname__}"):
				with self.assertRaisesRegex(frappe.PermissionError, "turned off"):
					frappe.is_whitelisted(fn)

	def test_a_queued_trigger_does_not_run(self):
		self.turn_off()
		with patch.object(frappe, "get_doc") as get_doc:
			self.assertIsNone(triggers.fire("T"))
		get_doc.assert_not_called()

	def test_triggers_queue_nothing(self):
		trigger = frappe._dict(name="T", agent="A", owner="Administrator", cron_expression="* * * * *")
		trigger.creation = "2020-01-01"
		doc = frappe._dict(doctype="ToDo", name="x")
		with (
			patch.object(triggers, "_doctype_triggers", return_value=[trigger]),
			patch.object(triggers, "agent_model", return_value="M"),
			patch.object(frappe, "has_permission", return_value=True),
			patch.object(frappe, "get_all", return_value=[trigger]),
			patch.object(frappe.db, "set_value"),
			patch.object(frappe, "enqueue") as enqueue,
		):
			dispatch(doc, "after_insert")
			dispatch_scheduled()
			self.assertEqual(enqueue.call_count, 2)
			self.turn_off()
			dispatch(doc, "after_insert")
			dispatch_scheduled()
			self.assertEqual(enqueue.call_count, 2)

	def test_knowledge_is_not_synced(self):
		with patch.object(ingest, "_ingest_source") as sync:
			ingest.ingest_source("S")
			self.turn_off()
			ingest.ingest_source("S")
		sync.assert_called_once()

	def test_nothing_is_embedded(self):
		with (
			patch.object(embedder, "_model_config", return_value={}),
			patch("flow_harness.model.embeddings.embed", return_value=[[0.1, 0.2]]) as embed,
		):
			self.assertEqual(embedder.probe_dimension("M"), 2)
			self.turn_off()
			with self.assertRaisesRegex(frappe.PermissionError, "turned off"):
				embedder.probe_dimension("M")
		embed.assert_called_once()
