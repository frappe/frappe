# Copyright (c) 2026, Frappe Technologies and contributors
# License: MIT. See LICENSE

from unittest.mock import patch

import frappe
from frappe.flow import Agent, agent_model
from frappe.flow.api import api, guest, setup
from frappe.flow.assistant import ASSISTANT_AGENT_NAME, sync_builtin_assistant
from frappe.flow.daemon.client import DaemonClient
from frappe.flow.lib.agent import sync_agents
from frappe.flow.lib.model import clear_enabled_cache, is_enabled
from frappe.flow.lib.session import new_session
from frappe.flow.permissions import FLOW_USER_ROLE
from frappe.flow.tests.test_fake_daemon import FakeDaemon
from frappe.flow.tests.test_flow_enabled import delete_models_and_providers
from frappe.flow.triggers import dispatch, dispatch_scheduled
from frappe.patches.v17_0.set_flow_default_model import execute as migrate
from frappe.tests import IntegrationTestCase

USER = "default-model@example.com"
AGENT = "frappe/Shipped Helper"


def shipped_agents() -> list[Agent]:
	"""What an app's `flow_agents` entry returns when it knows no model of the site."""
	return [Agent(name="Shipped Helper", instructions="Help.")]


def default_model() -> str | None:
	return frappe.db.get_single_value("Flow Settings", "default_model")


class DefaultModelCase(IntegrationTestCase):
	"""A site with the Assistant and an app's agent, before its first model."""

	def setUp(self):
		delete_models_and_providers()
		frappe.db.set_single_value("Flow Settings", "default_model", None)
		sync_builtin_assistant()
		frappe.db.set_value("Flow Agent", ASSISTANT_AGENT_NAME, {"enabled": 1, "model": None})
		get_hooks = frappe.get_hooks
		with patch(
			"frappe.get_hooks",
			side_effect=lambda hook=None, *args, **kwargs: (
				[f"{__name__}.shipped_agents"] if hook == "flow_agents" else get_hooks(hook, *args, **kwargs)
			),
		):
			sync_agents()
		self.daemon = FakeDaemon()
		self.enterContext(patch.dict(frappe.local.conf, {"flow_server_secret": "site-token"}))
		self.enterContext(patch.object(DaemonClient, "for_site", return_value=self.daemon))
		frappe.get_doc({"doctype": "Flow Provider", "provider": "openai", "enabled": 1}).insert()
		if not frappe.db.exists("User", USER):
			frappe.get_doc(
				{
					"doctype": "User",
					"email": USER,
					"first_name": "Default",
					"send_welcome_email": 0,
					"roles": [{"role": FLOW_USER_ROLE}],
				}
			).insert()

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()
		clear_enabled_cache()

	def model(self, title: str = "First Model", **fields):
		return frappe.get_doc(
			{
				"doctype": "Flow Model",
				"title": title,
				"model_id": "openai/gpt-4o-mini",
				"enabled": 1,
				**fields,
			}
		).insert()

	def choose(self, model: str | None) -> None:
		settings = frappe.get_doc("Flow Settings")
		settings.default_model = model
		settings.save()


class TestAppAgentFollowsTheDefault(DefaultModelCase):
	def test_an_agent_shipped_without_a_model_answers_once_the_admin_adds_one(self):
		self.assertFalse(frappe.db.get_value("Flow Agent", AGENT, "model"))
		self.assertIsNone(agent_model(AGENT))
		frappe.set_user(USER)
		with self.assertRaisesRegex(frappe.ValidationError, "has no model.*default model in Flow Settings"):
			new_session(AGENT)

		frappe.set_user("Administrator")
		first = self.model()
		self.assertEqual(default_model(), first.name)

		frappe.set_user(USER)
		chat = new_session(AGENT)
		self.assertEqual(chat.model, first.name)
		self.assertEqual(self.daemon.configs[chat.name]["model"], "openai/gpt-4o-mini")
		self.assertTrue(chat.chat("hi").name)

	def test_changing_the_default_moves_new_chats_only(self):
		first = self.model()
		second = self.model("Second Model", model_id="openai/gpt-4o")
		own = frappe.get_doc(
			{"doctype": "Flow Agent", "title": "Own Model", "instructions": "x", "model": first.name}
		).insert()
		frappe.set_user(USER)
		old = new_session(AGENT)

		frappe.set_user("Administrator")
		self.choose(second.name)

		frappe.set_user(USER)
		self.assertEqual(new_session(AGENT).model, second.name)
		self.assertEqual(frappe.get_doc("Flow Session", old.name).current_model(), first.name)
		self.assertEqual(new_session(own.name).model, first.name)
		boot = api.boot()
		self.assertEqual(boot["default_model"], second.name)
		models = {agent.name: agent.model for agent in boot["agents"]}
		self.assertEqual((models[AGENT], models[own.name]), (second.name, first.name))

	def test_a_sub_agent_without_a_model_runs_on_the_default(self):
		lead = frappe.get_doc(
			{"doctype": "Flow Agent", "title": "Lead", "instructions": "x", "sub_agents": [{"agent": AGENT}]}
		).insert()
		with self.assertRaisesRegex(frappe.ValidationError, "Sub-agent .* has no model"):
			lead.subagent_configs(None, {})
		self.model()
		self.assertEqual(lead.subagent_configs(None, {})[0]["model"], "openai/gpt-4o-mini")

	def test_a_guest_chat_without_a_model_is_refused(self):
		frappe.db.set_value("Flow Agent", AGENT, "chat_access", "Guests")
		frappe.set_user("Guest")
		with self.assertRaisesRegex(frappe.ValidationError, "has no model"):
			guest.start(AGENT)

	def test_triggers_wait_for_a_model(self):
		for title, event in (
			("On ToDo", {"event": "DocType Event", "target_doctype": "ToDo", "doc_event": "after_insert"}),
			("Every Minute", {"event": "Scheduled", "cron_expression": "* * * * *"}),
		):
			trigger = frappe.get_doc(
				{"doctype": "Flow Trigger", "title": title, "agent": AGENT, "prompt_template": "Go", **event}
			).insert()
		frappe.db.set_value("Flow Trigger", trigger.name, "creation", "2020-01-01")
		todo = frappe.get_doc({"doctype": "ToDo", "description": "x"}).insert()
		with patch("frappe.enqueue") as enqueue:
			dispatch(todo, "after_insert")
			dispatch_scheduled()
			self.assertEqual([c for c in enqueue.call_args_list if "triggers.fire" in c.args[0]], [])

			self.model()
			dispatch(todo, "after_insert")
			dispatch_scheduled()
			self.assertEqual(len([c for c in enqueue.call_args_list if "triggers.fire" in c.args[0]]), 2)


class TestTheAdminSeesWhatToFix(DefaultModelCase):
	def needed(self) -> bool:
		return api.boot()["default_model_needed"]

	def test_boot_says_when_agents_wait_for_the_default(self):
		self.assertFalse(self.needed(), "the first model becomes the default")
		first = self.model()
		self.model("Second Model")
		self.assertFalse(self.needed())
		self.choose(None)
		self.assertTrue(self.needed())

		self.choose(first.name)
		frappe.db.set_value("Flow Model", first.name, "enabled", 0)
		self.assertTrue(self.needed())
		frappe.set_user(USER)
		self.assertFalse(self.needed(), "only who may change the settings is told")

		frappe.set_user("Administrator")
		frappe.db.set_value("Flow Agent", {"enabled": 1}, "model", "Second Model")
		self.assertFalse(self.needed(), "no agent uses the default")


class TestAgentSync(DefaultModelCase):
	def test_code_names_a_model_only_if_the_site_has_it(self):
		Agent(name="Named", instructions="x", model="Missing Model").sync()
		self.assertFalse(frappe.db.get_value("Flow Agent", "frappe/Named", "model"))

		first = self.model()
		named = Agent(name="Named Again", instructions="x", model=first.name)
		named.sync()
		self.assertEqual(frappe.db.get_value("Flow Agent", "frappe/Named Again", "model"), first.name)

		# an admin who clears it wants the default: no sync brings the code's back
		frappe.db.set_value("Flow Agent", "frappe/Named Again", "model", None)
		named.sync()
		self.assertFalse(frappe.db.get_value("Flow Agent", "frappe/Named Again", "model"))


class TestFillingTheDefault(DefaultModelCase):
	def test_only_the_first_chat_model_that_is_on_fills_it(self):
		off = self.model("Off Model", enabled=0)
		self.assertFalse(default_model())
		off.enabled = 1
		off.save()
		self.assertEqual(default_model(), off.name)
		self.model("Later Model")
		self.assertEqual(default_model(), off.name)

		# turned off, it stays the default, and nothing takes its place
		off.enabled = 0
		off.save()
		self.model("Latest Model")
		self.assertEqual(default_model(), off.name)

	def test_a_saved_model_added_again_fills_it(self):
		self.model("Saved Model", enabled=0)
		setup._save_model("openai", "gpt-4o-mini")
		self.assertEqual(default_model(), "Saved Model")

	def test_the_first_runs_pick_replaces_a_default_that_is_off(self):
		only = self.model()
		only.enabled = 0
		only.save()
		with patch.object(setup, "_check", return_value=None):
			setup.add_model("openai", "gpt-5-mini")
			self.assertEqual(default_model(), only.name)
			picked = setup.add_model("openai", "gpt-5", for_chat=1)["name"]
			self.assertEqual(default_model(), picked)
			# while the default answers, it stays
			setup.add_model("openai", "gpt-5-nano", for_chat=1)
		self.assertEqual(default_model(), picked)

	def test_saving_another_model_does_not_refill_a_default_the_admin_cleared(self):
		first = self.model()
		self.choose(None)
		first.reload()
		first.extra_params = '{"temperature": 0}'
		first.save()
		self.assertFalse(default_model())

	def test_a_web_search_without_its_key_does_not_stop_a_fill_or_a_rename(self):
		frappe.db.set_single_value("Flow Settings", "search_provider", "Brave")
		first = self.model()
		self.assertEqual(default_model(), first.name)
		frappe.rename_doc("Flow Model", first.name, "Renamed Model")
		self.assertEqual(default_model(), "Renamed Model")

	def test_the_default_chats_and_cannot_be_deleted(self):
		first = self.model()
		with self.assertRaises(frappe.LinkExistsError):
			frappe.delete_doc("Flow Model", first.name)
		with patch("frappe.flow.knowledge.embedder.probe_dimension", return_value=3):
			embedding = self.model("Embedder", model_id="openai/text-embedding-3-small", embedding=1)
		self.assertEqual(default_model(), first.name)
		with self.assertRaisesRegex(frappe.ValidationError, "is an embedding model"):
			self.choose(embedding.name)

	def test_a_default_marked_as_an_embedding_model_gives_way_to_the_next_chat_model(self):
		first, other = self.model(), self.model("Other Model")
		frappe.db.set_single_value("Flow Settings", "small_model", first.name)
		other.embedding = 1
		first.embedding = 1
		with patch("frappe.flow.knowledge.embedder.probe_dimension", return_value=3):
			other.save()
			self.assertEqual(default_model(), first.name)
			first.save()
		self.assertFalse(default_model())
		self.assertFalse(frappe.db.get_single_value("Flow Settings", "small_model"))
		self.assertFalse(is_enabled())
		chat = self.model("Chat Model")
		self.assertEqual(default_model(), chat.name)
		self.assertTrue(is_enabled())


class TestFillingTheEmbeddingModel(DefaultModelCase):
	def setUp(self):
		super().setUp()
		frappe.db.set_single_value(
			"Flow Knowledge Settings", {"embedding_model": None, "embedding_dimension": 0}
		)
		self.probe = self.enterContext(
			patch("frappe.flow.knowledge.embedder.probe_dimension", return_value=3)
		)

	def embedder(self, title: str = "Embedder", **fields):
		return self.model(title, model_id="openai/text-embedding-3-small", embedding=1, **fields)

	def knowledge(self) -> tuple[str | None, int]:
		settings = frappe.get_doc("Flow Knowledge Settings")
		return settings.embedding_model or None, settings.embedding_dimension

	def test_only_the_first_embedding_model_that_is_on_fills_it(self):
		self.model()
		off = self.embedder(enabled=0)
		self.assertEqual(self.knowledge(), (None, 0))
		off.enabled = 1
		off.save()
		self.assertEqual(self.knowledge(), (off.name, 3))

		self.embedder("Later Embedder")
		self.assertEqual(self.knowledge(), (off.name, 3))
		self.probe.assert_called_once_with(off.name)

	def test_a_model_knowledge_cannot_use_is_saved_and_the_admin_told_why(self):
		self.probe.side_effect = frappe.ValidationError("Invalid API key")
		frappe.clear_messages()
		model = self.embedder()
		self.assertTrue(frappe.db.exists("Flow Model", model.name))
		self.assertEqual(self.knowledge(), (None, 0))
		(message,) = frappe.get_message_log()
		self.assertEqual(
			(message.message, message.indicator),
			("Saved, but Knowledge can't use this model yet: Invalid API key", "orange"),
		)

		# turned off and on again, it is tried again
		self.probe.side_effect = None
		for enabled in (0, 1):
			model.enabled = enabled
			model.save()
		self.assertEqual(self.knowledge(), (model.name, 3))

	def test_the_default_marked_as_an_embedding_model_becomes_knowledges(self):
		# the site's first model, so the default until the admin marks it
		for error, knowledge in (
			(frappe.ValidationError("Invalid API key"), (None, 0)),
			(None, ("Embedder", 3)),
		):
			with self.subTest(error=error):
				self.probe.side_effect = error
				model = self.model("Embedder", model_id="openai/text-embedding-3-small")
				self.assertEqual(default_model(), model.name)
				model.embedding = 1
				model.save()
				self.assertFalse(default_model())
				self.assertEqual(self.knowledge(), knowledge)
				if error:
					model.delete()

	def test_a_migrate_does_not_wait_for_a_model(self):
		with patch.dict(frappe.flags, {"in_migrate": True}):
			self.embedder()
		self.probe.assert_not_called()
		self.assertEqual(self.knowledge(), (None, 0))


class TestMigrate(DefaultModelCase):
	"""A site from before the default model, where each agent has its own."""

	def assistant_on(self, model: str) -> None:
		frappe.db.set_single_value("Flow Settings", "default_model", None)
		frappe.db.set_value("Flow Agent", ASSISTANT_AGENT_NAME, "model", model)
		frappe.db.set_value("Flow Agent", AGENT, "model", model)
		clear_enabled_cache()

	def own(self, agent: str) -> str | None:
		return frappe.db.get_value("Flow Agent", agent, "model")

	def test_the_assistant_keeps_its_model_by_following_the_default(self):
		self.model()
		second = self.model("Second Model")
		self.assistant_on(second.name)
		migrate()
		self.assertEqual((default_model(), self.own(ASSISTANT_AGENT_NAME)), (second.name, None))
		self.assertEqual(agent_model(ASSISTANT_AGENT_NAME), second.name)
		self.assertEqual(self.own(AGENT), second.name)

		# a later pick stays, though it is the default's
		frappe.db.set_value("Flow Agent", ASSISTANT_AGENT_NAME, "model", second.name)
		migrate()
		self.assertEqual(self.own(ASSISTANT_AGENT_NAME), second.name)

	def test_a_site_whose_assistant_has_a_disabled_model_keeps_flow(self):
		dead = self.model("Dead Model")
		live = self.model("Live Model")
		dead.enabled = 0
		dead.save()
		self.assistant_on(dead.name)
		self.assertFalse(is_enabled())
		migrate()
		clear_enabled_cache()
		self.assertEqual((default_model(), self.own(ASSISTANT_AGENT_NAME)), (live.name, None))
		self.assertTrue(is_enabled())
		frappe.set_user(USER)
		self.assertEqual(new_session().model, live.name)

	def test_other_agents_keep_a_model_that_cannot_answer(self):
		dead = self.model("Dead Model")
		live = self.model("Live Model")
		dead.enabled = 0
		dead.save()
		self.assistant_on(dead.name)
		frappe.db.set_value("Flow Agent", ASSISTANT_AGENT_NAME, "enabled", 0)
		migrate()
		self.assertEqual((default_model(), self.own(AGENT)), (live.name, dead.name))

	def test_a_site_without_a_chat_model_waits_for_its_first(self):
		dead = self.model("Dead Model")
		dead.enabled = 0
		dead.save()
		self.assistant_on(dead.name)
		migrate()
		self.assertFalse(default_model())
		self.assertFalse(self.own(ASSISTANT_AGENT_NAME))
		first = self.model()
		self.assertEqual(agent_model(ASSISTANT_AGENT_NAME), first.name)
		self.assertTrue(is_enabled())
