# Copyright (c) 2026, Frappe Technologies and contributors
# License: MIT. See LICENSE

from unittest.mock import patch

import frappe
from frappe.flow import is_enabled
from frappe.flow.assistant import ASSISTANT_AGENT_NAME, sync_builtin_assistant
from frappe.flow.lib.model import SITE_PROVIDER, clear_enabled_cache
from frappe.flow.tests.test_permissions import _user
from frappe.tests import IntegrationTestCase

USER = "flow-enabled@example.com"
GROVE_KEY = [{"gateway_url": "https://grove.example.com", "api_key": "grove-key"}]


def delete_models_and_providers():
	for doctype in ("Flow Model", "Flow Provider"):
		for name in frappe.get_all(doctype, pluck="name"):
			frappe.delete_doc(doctype, name, force=True)
	clear_enabled_cache()


class TestFlowEnabled(IntegrationTestCase):
	def setUp(self):
		delete_models_and_providers()
		# only the Assistant, on the default model, which the first model becomes
		frappe.db.set_value("Flow Agent", {"name": ("!=", ASSISTANT_AGENT_NAME)}, "enabled", 0)
		sync_builtin_assistant()
		frappe.db.set_value("Flow Agent", ASSISTANT_AGENT_NAME, {"enabled": 1, "model": None})
		_user(USER)

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()
		clear_enabled_cache()

	def _is_enabled(self) -> bool:
		with self.set_user(USER):
			return is_enabled()

	def _provider(self, provider: str = "openai"):
		return frappe.get_doc({"doctype": "Flow Provider", "provider": provider, "enabled": 1}).insert()

	def _model(self, **fields):
		return frappe.get_doc(
			{
				"doctype": "Flow Model",
				"title": "Enabled Check Model",
				"model_id": "openai/gpt-4o-mini",
				"enabled": 1,
				**fields,
			}
		).insert()

	def test_flow_is_enabled_with_a_provider_and_a_chat_model(self):
		self.assertFalse(self._is_enabled())

		self._provider()
		self.assertFalse(self._is_enabled())

		model = self._model()
		self.assertTrue(self._is_enabled())

		model.db_set("enabled", 0)
		self.assertFalse(self._is_enabled())

	def test_deleting_the_last_chat_model_disables_flow(self):
		self._provider()
		model = self._model()
		self.assertTrue(self._is_enabled())

		frappe.delete_doc("Flow Model", model.name, force=True)
		self.assertFalse(self._is_enabled())

	def test_a_model_with_its_own_key_needs_no_provider(self):
		self._model(api_key="sk-own")
		self.assertTrue(self._is_enabled())

	def test_a_model_on_a_provider_flow_dropped_does_not_enable_flow(self):
		doc = frappe.get_doc(
			{
				"doctype": "Flow Model",
				"title": "Dropped Model",
				"model_id": "bedrock/claude-x",
				"api_key": "sk-own",
				"enabled": 1,
			}
		)
		doc.flags.ignore_validate = True
		doc.insert()
		self.assertFalse(self._is_enabled())

	def test_another_providers_row_does_not_enable_a_model(self):
		self._provider("anthropic")
		self._model()
		self.assertFalse(self._is_enabled())

	def test_an_embedding_model_alone_does_not_enable_flow(self):
		self._provider()
		with patch("frappe.flow.knowledge.embedder.probe_dimension", return_value=3):
			self._model(embedding=1)
		self.assertFalse(self._is_enabled())

	def test_flow_is_enabled_only_while_an_enabled_agent_has_a_model_that_answers(self):
		self._provider()
		default = self._model()
		other = self._model(title="Another Chat Model")
		self.assertTrue(self._is_enabled())

		default.enabled = 0
		default.save()
		self.assertFalse(self._is_enabled())

		settings = frappe.get_doc("Flow Settings")
		settings.default_model = other.name
		settings.save()
		self.assertTrue(self._is_enabled())

		assistant = frappe.get_doc("Flow Agent", ASSISTANT_AGENT_NAME)
		assistant.enabled = 0
		assistant.save()
		self.assertFalse(self._is_enabled())

		# the default is off again, but this agent has its own
		frappe.db.set_single_value("Flow Settings", "default_model", default.name)
		frappe.get_doc(
			{"doctype": "Flow Agent", "title": "Own Model", "instructions": "x", "model": other.name}
		).insert()
		self.assertTrue(self._is_enabled())

	def test_a_grove_key_does_not_enable_flow_until_grove_is_added(self):
		with patch.dict(frappe.conf, {"ai_keys": GROVE_KEY}):
			self.assertFalse(self._is_enabled())

			self._provider(SITE_PROVIDER)
			self._model(provider=SITE_PROVIDER, model_id="openai/gpt-6-luna")
			self.assertTrue(self._is_enabled())
