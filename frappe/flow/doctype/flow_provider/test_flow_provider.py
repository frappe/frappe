# Copyright (c) 2026, Frappe Technologies and Contributors
# See license.txt

from typing import Any
from unittest.mock import patch

import frappe
from frappe.flow.lib.model import model_config
from frappe.tests import IntegrationTestCase


def _provider(**overrides: Any) -> dict:
	doc = {"doctype": "Flow Provider", "provider": "openrouter", "api_key": "sk-provider", "enabled": 1}
	doc.update(overrides)
	return doc


def _model(**overrides: Any) -> dict:
	doc = {
		"doctype": "Flow Model",
		"title": "Test Provider Model",
		"model_id": "openrouter/test/model",
		"enabled": 1,
	}
	doc.update(overrides)
	return doc


def _legacy(doc: dict):
	doc = frappe.get_doc(doc)
	doc.flags.ignore_validate = True
	return doc.insert()


class TestFlowProviderValidation(IntegrationTestCase):
	def tearDown(self):
		frappe.db.rollback()

	def test_a_provider_is_one_flow_knows_with_an_http_base_url(self):
		for overrides, error in (
			({"provider": "not-a-real-provider"}, "doesn't know"),
			# Codex signs in, and the mock is for tests
			({"provider": "codex"}, "doesn't know"),
			({"provider": "mock"}, "doesn't know"),
			({"base_url": "not-a-url"}, "Base URL"),
			# Azure has no address but the resource's own
			({"provider": "azure"}, "Azure resource"),
		):
			with self.subTest(**overrides), self.assertRaisesRegex(frappe.ValidationError, error):
				frappe.get_doc(_provider(**overrides)).insert()
		with self.subTest("Azure keeps its address, but one saved without it can still be turned off"):
			azure = frappe.get_doc(_provider(provider="azure", base_url="https://acme.openai.azure.com"))
			azure.insert()
			azure.base_url = ""
			with self.assertRaisesRegex(frappe.ValidationError, "Azure resource"):
				azure.save()
			azure.delete()
			old = _legacy(_provider(provider="azure"))
			old.flags.ignore_validate = False
			old.enabled = 0
			old.save()
		with self.subTest("one saved before Flow dropped it can still be turned off"):
			old = _legacy(_provider(provider="bedrock"))
			old.flags.ignore_validate = False
			old.enabled = 0
			old.save()
		with self.subTest("LiteLLM's names for a server of one's own still save"):
			frappe.get_doc(_provider(provider="custom_openai", base_url="https://gw.example.com/v1")).insert()
		with self.subTest("a server of one's own needs its API"):
			own = frappe.get_doc(
				_provider(provider="acme-own", api="chat_completions", base_url="https://gw.example.com")
			).insert()
			own.api = ""
			with self.assertRaisesRegex(frappe.ValidationError, "doesn't know"):
				own.save()
		with self.subTest("named by its lowercase name"):
			doc = frappe.get_doc(_provider(provider="OpenRouter")).insert()
			self.assertEqual((doc.name, doc.provider), ("openrouter", "openrouter"))

	def test_a_provider_of_ones_own_says_its_api_and_takes_a_name_flow_does_not_know(self):
		own = {"provider": "my-server", "api": "chat_completions", "base_url": "https://ai.example.com/v1"}
		for overrides, error in (
			({"provider": "my server"}, "lowercase letters"),
			({"provider": "deepseek"}, "knows"),
			({"provider": "grove"}, "knows"),
			({"base_url": None}, "Base URL"),
		):
			with self.subTest(**overrides), self.assertRaisesRegex(frappe.ValidationError, error):
				frappe.get_doc(_provider(**{**own, **overrides})).insert()
		frappe.get_doc(_provider(**own)).insert()
		model = frappe.get_doc(_model(provider="my-server", model_id="qwen3", api_key=None)).insert()
		self.assertEqual(
			model_config(model.name),
			{
				"model": "my-server/qwen3",
				"api_key": "sk-provider",
				"api_base": "https://ai.example.com/v1",
				"api": "chat_completions",
			},
		)
		self.assertEqual(model_config(model.name)["api"], "chat_completions")

	def test_a_provider_cannot_be_renamed(self):
		# its models' ids start with its name
		doc = frappe.get_doc(_provider()).insert()
		with self.assertRaisesRegex(frappe.ValidationError, "not allowed to be renamed"):
			frappe.rename_doc("Flow Provider", doc.name, "renamed-provider")


class TestProviderCredentialResolution(IntegrationTestCase):
	def tearDown(self):
		frappe.db.rollback()

	def test_a_model_takes_what_it_lacks_from_its_enabled_provider(self):
		for label, provider, model, key, expected in (
			("the provider's key", {}, {}, "api_key", "sk-from-provider"),
			("the model's own key first", {}, {"api_key": "sk-on-model"}, "api_key", "sk-on-model"),
			("no key from a disabled provider", {"enabled": 0}, {}, "api_key", None),
			("no key without a provider row", None, {}, "api_key", None),
			(
				"the provider's base URL",
				{"base_url": "http://gateway.local"},
				{},
				"api_base",
				"http://gateway.local",
			),
		):
			with self.subTest(label):
				if provider is not None:
					frappe.get_doc(_provider(api_key="sk-from-provider", **provider)).insert()
				doc = frappe.get_doc(_model(**model)).insert()
				self.assertEqual(model_config(doc.name)[key], expected)
			frappe.db.rollback()


SITE_KEY = {"ai_keys": [{"gateway_url": "https://ai.example.com", "api_key": "grove-key"}]}


class TestSiteKeyCredentials(IntegrationTestCase):
	"""A Grove model is called with the key Frappe Cloud writes into site config."""

	def tearDown(self):
		frappe.db.rollback()

	def _grove_model(self, model: str) -> str:
		if not frappe.db.exists("Flow Provider", "grove"):
			frappe.get_doc(_provider(provider="grove", api_key=None)).insert()
		return frappe.get_doc(_model(title=f"Site {model}", provider="grove", model_id=model)).insert().name

	def test_a_grove_model_takes_the_site_key_and_its_gateway(self):
		name = self._grove_model("gpt-x")
		with patch.dict(frappe.conf, SITE_KEY):
			config = model_config(name)
		self.assertEqual(
			(config["model"], config["api_key"], config["api_base"]),
			("grove/gpt-x", "grove-key", "https://ai.example.com"),
		)

<<<<<<< HEAD
	def test_calls_outside_the_flow_server_reach_the_gateway_api_the_flow_server_picks(self):
		from frappe.flow.lib.model import litellm_route

		gateway = "https://ai.example.com"
		self.assertEqual(
			litellm_route("grove/claude-x", gateway), ("anthropic/claude-x", f"{gateway}/anthropic")
		)
		self.assertEqual(litellm_route("grove/gpt-x", gateway), ("openai/gpt-x", f"{gateway}/openai/v1"))
		self.assertEqual(litellm_route("openai/gpt-x", None), ("openai/gpt-x", None))

		# a provider LiteLLM maps for chat only embeds by another route, at the same base
		server = "http://models.example.com/v1"
		self.assertEqual(litellm_route("custom_openai/emb-x", server), ("custom_openai/emb-x", server))
		self.assertEqual(
			litellm_route("custom_openai/emb-x", server, embedding=True), ("openai/emb-x", server)
		)
		self.assertEqual(
			litellm_route("ollama_chat/nomic-embed-text", "http://localhost:11434", embedding=True),
			("ollama/nomic-embed-text", "http://localhost:11434"),
		)
		# without an address it would reach OpenAI itself
		self.assertEqual(
			litellm_route("custom_openai/emb-x", None, embedding=True), ("custom_openai/emb-x", None)
		)
		self.assertEqual(
			litellm_route("openai/text-embedding-3-small", None, embedding=True),
			("openai/text-embedding-3-small", None),
		)

=======
>>>>>>> a2b6d95 (feat(flow): drop litellm from Frappe's Flow)
	def test_a_grove_model_without_a_site_key_says_so(self):
		name = self._grove_model("gpt-x")
		with (
			patch.dict(frappe.conf, {"ai_keys": []}),
			self.assertRaisesRegex(frappe.ValidationError, "Grove key"),
		):
			model_config(name)

	def test_a_grove_model_stops_when_grove_is_turned_off(self):
		name = self._grove_model("gpt-x")
		frappe.db.set_value("Flow Provider", "grove", "enabled", 0)
		with (
			patch.dict(frappe.conf, SITE_KEY),
			self.assertRaisesRegex(frappe.ValidationError, "Grove is turned off"),
		):
			model_config(name)
