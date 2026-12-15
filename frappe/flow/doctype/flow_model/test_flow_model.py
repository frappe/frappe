# Copyright (c) 2026, Frappe Technologies and Contributors
# See license.txt

from typing import Any
from unittest.mock import Mock, patch

import requests

import frappe
from frappe.flow.doctype.flow_model.flow_model import _detect_context_window, get_provider_models
from frappe.tests import IntegrationTestCase


def _model(**overrides: Any) -> dict:
	doc = {
		"doctype": "Flow Model",
		"title": "Test Model",
		"model_id": "openai/gpt-4o-mini",
		"enabled": 1,
	}
	doc.update(overrides)
	return doc


class TestFlowModelValidation(IntegrationTestCase):
	def tearDown(self):
		frappe.db.rollback()

	def test_a_valid_model_is_saved_trimmed(self):
		doc = frappe.get_doc(
			_model(
				title="  Padded  ", model_id="  openai/gpt-4o-mini  ", base_url="  https://api.example.com  "
			)
		).insert()
		self.assertEqual(
			(doc.title, doc.model_id, doc.base_url),
			("Padded", "openai/gpt-4o-mini", "https://api.example.com"),
		)
		for i, (model_id, base_url) in enumerate(
			(
				("openrouter/~anthropic/claude-sonnet-latest", None),
				("openai/gpt-4o-mini", "http://localhost:11434"),
			)
		):
			doc = frappe.get_doc(_model(title=f"Valid {i}", model_id=model_id, base_url=base_url)).insert()
			with self.subTest(model_id=model_id, base_url=base_url):
				self.assertEqual((doc.model_id, doc.base_url), (model_id, base_url))

	def test_invalid_settings_are_refused(self):
		# Format validation runs first and rejects these before reaching the provider check.
		cases = [
			({"model_id": bad}, "Model ID")
			for bad in ("missing-slash", "Uppercase/model", "openai/", "/no-provider", "openai/~")
		]
		cases += [
			({"base_url": bad}, "Base URL")
			for bad in ("ftp://example.com", "not-a-url", "example.com", "//example.com")
		]
		cases += [({"extra_params": bad}, "Extra Params") for bad in ("{not json", "[1, 2]")]
		cases.append(({"model_id": "not_a_real_provider/some-model"}, "doesn't know"))
		for overrides, error in cases:
			with self.subTest(**overrides), self.assertRaisesRegex(frappe.ValidationError, error):
				frappe.get_doc(_model(**overrides)).insert()

	def test_a_provider_flow_has_no_client_for_is_refused(self):
		# Bedrock and Vertex wait for clients of their own
		with self.assertRaisesRegex(frappe.ValidationError, "doesn't know the provider"):
			frappe.get_doc(_model(model_id="bedrock/cohere.embed-v4:0", embedding=1)).insert()

	def test_a_model_saved_before_its_provider_was_dropped_can_be_turned_off(self):
		doc = frappe.get_doc(_model(model_id="bedrock/claude-x"))
		doc.flags.ignore_validate = True
		doc.insert()
		doc.flags.ignore_validate = False
		doc.enabled = 0
		doc.save()
		# but not moved to another provider Flow doesn't know
		doc.model_id = "vertex_ai/gemini-x"
		with self.assertRaisesRegex(frappe.ValidationError, "doesn't know the provider"):
			doc.save()

	def test_extra_params_go_with_every_call_and_clear_to_empty(self):
		doc = frappe.get_doc(_model(extra_params='{"provider": {"zdr": true}}')).insert()
		self.assertEqual(doc.model_params(), {"provider": {"zdr": True}})
		with patch("frappe.flow.lib.model.ping_model") as ask:
			self.assertTrue(doc.test_connection()["ok"])
		self.assertEqual(ask.call_args.kwargs["params"], {"provider": {"zdr": True}})

		doc.extra_params = ""  # what Desk sends for an emptied editor
		doc.save()
		self.assertIsNone(frappe.db.get_value("Flow Model", doc.name, "extra_params"))


class TestFlowModelProvider(IntegrationTestCase):
	def setUp(self):
		if not frappe.db.exists("Flow Provider", "anthropic"):
			frappe.get_doc({"doctype": "Flow Provider", "provider": "anthropic"}).insert()

	def tearDown(self):
		frappe.db.rollback()

	def test_a_linked_provider_prefixes_the_model_id_once(self):
		for i, model_id in enumerate(("claude-sonnet-4-6", "anthropic/claude-sonnet-4-6")):
			with self.subTest(model_id=model_id):
				doc = frappe.get_doc(
					_model(title=f"Linked {i}", provider="anthropic", model_id=model_id)
				).insert()
				self.assertEqual(doc.model_id, "anthropic/claude-sonnet-4-6")
				doc.save()
				self.assertEqual(doc.model_id, "anthropic/claude-sonnet-4-6")


class TestContextWindow(IntegrationTestCase):
	def tearDown(self):
		frappe.db.rollback()

	def test_the_window_comes_from_the_bundled_list(self):
		for model_id, window in (
			("openai/gpt-6-luna", 272000),
			# a gateway's id: the one behind its prefix
			("grove/openai/gpt-6-luna", 272000),
			("custom/openai/gpt-6-luna", 272000),
			("vendor/unknown", 0),
			("grove/vendor/unknown", 0),
		):
			with self.subTest(model_id=model_id):
				self.assertEqual(_detect_context_window(model_id), window)

	def test_the_window_follows_the_model_id_and_keeps_the_last_one_found(self):
		limits = "flow_harness.model.catalog.model_limits"
		with patch(limits, return_value=(128000, None)):
			doc = frappe.get_doc(_model()).insert()
		self.assertEqual(doc.context_window, 128000)

		# a model the list does not know keeps the prior value
		with patch(limits, return_value=(None, None)):
			doc.model_id = "anthropic/made-up-model-xyz"
			doc.save()
		self.assertEqual(doc.context_window, 128000)

		with patch(limits, return_value=(1000000, None)):
			doc.model_id = "anthropic/claude-x"
			doc.save()
		self.assertEqual(doc.context_window, 1000000)


class TestProviderModels(IntegrationTestCase):
	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()

<<<<<<< HEAD
<<<<<<< HEAD
	def test_grove_lists_both_its_apis_with_the_site_key_and_never_loads_litellm(self):
=======
	def test_grove_lists_both_its_apis_with_the_site_key(self):
>>>>>>> afdd7ea (fix(flow): fit the LiteLLM removal to develop's moved settings and embedding checks)
		site_key = {"ai_keys": [{"gateway_url": "https://ai.example.com/", "api_key": "grove-key"}]}
		lists = {
			"https://ai.example.com/openai/v1/models": {
				"data": [
					{"id": "openai/gpt-6-luna"},
					{"id": "morph/glm-5.3-flash"},
					{"id": "anthropic/claude-y"},
				]
			},
			# each list gives only what Flow sends to its API
			"https://ai.example.com/anthropic/v1/models": {
				"data": [{"id": "anthropic/claude-x"}, {"id": "deepseek/deepseek-z"}]
			},
		}
		with (
<<<<<<< HEAD
			patch.dict(sys.modules, {"litellm": None}),  # makes `import litellm` fail
=======
>>>>>>> afdd7ea (fix(flow): fit the LiteLLM removal to develop's moved settings and embedding checks)
			patch.dict(frappe.conf, site_key),
			patch("requests.get", side_effect=lambda url, **_: _response(lists[url])) as get,
		):
			self.assertEqual(
				get_provider_models("grove"),
				["grove/anthropic/claude-x", "grove/morph/glm-5.3-flash", "grove/openai/gpt-6-luna"],
			)
			self.assertEqual(get.call_args.kwargs["headers"], {"Authorization": "Bearer grove-key"})

			# one list down leaves the other's models
			anthropic = lists["https://ai.example.com/anthropic/v1/models"]
			get.side_effect = [requests.ConnectionError(), _response(anthropic)]
			self.assertEqual(get_provider_models("grove"), ["grove/anthropic/claude-x"])

		with patch.dict(frappe.conf, {"ai_keys": []}), patch("frappe.get_site_config", return_value={}):
			self.assertEqual(get_provider_models("grove"), [], "a site without a key")
<<<<<<< HEAD
=======
	def test_grove_has_no_list(self):
		self.assertEqual(get_provider_models("grove"), [])
>>>>>>> a2b6d95 (feat(flow): drop litellm from Frappe's Flow)
=======
>>>>>>> afdd7ea (fix(flow): fit the LiteLLM removal to develop's moved settings and embedding checks)

	def test_a_providers_models_are_asked_live_and_saved_with_its_prefix(self):
		frappe.get_doc({"doctype": "Flow Provider", "provider": "groq", "api_key": "test-key"}).insert()
		for provider, api, base_url in (
			("my-gateway", "chat_completions", "https://gw.example.com/v1/"),
			("my-claude", "anthropic_messages", "https://claude.example.com"),
		):
			doc = {"doctype": "Flow Provider", "provider": provider, "api": api, "api_key": "test-key"}
			frappe.get_doc({**doc, "base_url": base_url}).insert()
		for provider in ("anthropic", "gemini"):
			if not frappe.db.exists("Flow Provider", provider):
				frappe.get_doc({"doctype": "Flow Provider", "provider": provider}).insert()

		body = {"data": [{"id": "llama-3.3-70b"}, {"id": "groq/compound"}, {"object": "list"}]}
		with self.subTest("groq"), patch("requests.get", return_value=_response(body)) as get:
			# Groq's own groq/compound still gets the prefix
			self.assertEqual(get_provider_models("groq"), ["groq/groq/compound", "groq/llama-3.3-70b"])
			self.assertEqual(get.call_args.args[0], "https://api.groq.com/openai/v1/models")
			self.assertEqual(get.call_args.kwargs["headers"], {"Authorization": "Bearer test-key"})

		body = {"data": [{"id": "openai/gpt-6-sol"}]}
		with self.subTest("a base URL"), patch("requests.get", return_value=_response(body)) as get:
			self.assertEqual(get_provider_models("my-gateway"), ["my-gateway/openai/gpt-6-sol"])
			self.assertEqual(get.call_args.args[0], "https://gw.example.com/v1/models")
			self.assertEqual(get.call_args.kwargs["headers"], {"Authorization": "Bearer test-key"})
		# a server of one's own lists its models as the service its API comes from does
		with self.subTest("an API of one's own"), patch("requests.get", return_value=_response(body)) as get:
			self.assertEqual(get_provider_models("my-claude"), ["my-claude/openai/gpt-6-sol"])
			self.assertEqual(get.call_args.kwargs["headers"]["x-api-key"], "test-key")
			# at Anthropic's versioned path, as its client asks
			self.assertEqual(get.call_args.args[0], "https://claude.example.com/v1/models")

		for provider, body, models, params in (
			("anthropic", {"data": [{"id": "claude-x"}]}, ["anthropic/claude-x"], {"limit": 1000}),
			("gemini", {"models": [{"name": "models/gemini-x"}]}, ["gemini/gemini-x"], {"pageSize": 1000}),
		):
			with self.subTest(provider), patch("requests.get", return_value=_response(body)) as get:
				self.assertEqual(get_provider_models(provider), models)  # every model on one page
				self.assertEqual(get.call_args.kwargs["params"], params)

		with (
			self.subTest("the bundled list when the provider does not answer"),
			patch("requests.get", side_effect=requests.ConnectionError("down")),
			patch("flow_harness.model.catalog.bundled_model_ids", return_value=["llama-3.3-70b"]) as listed,
		):
			self.assertEqual(get_provider_models("groq"), ["groq/llama-3.3-70b"])
			listed.assert_called_once_with("groq")

		# Azure lists every model it has, not the resource's deployments
		azure = {"doctype": "Flow Provider", "provider": "azure", "api_key": "test-key"}
		frappe.get_doc({**azure, "base_url": "https://acme.openai.azure.com"}).insert()
		with self.subTest("Azure's bundled list, unasked"), patch("requests.get") as get:
			self.assertIn("azure/gpt-4o", get_provider_models("azure"))
			get.assert_not_called()

		frappe.set_user("Guest")
		with self.subTest("nothing for users who cannot edit models"), patch("requests.get") as get:
			self.assertEqual(get_provider_models("groq"), [])
			get.assert_not_called()


def _response(body: dict) -> Mock:
	response = Mock()
	response.json.return_value = body
	return response
