# Copyright (c) 2026, Frappe Technologies and contributors
# License: MIT. See LICENSE

import sys
from types import SimpleNamespace
from unittest.mock import patch

import requests

import frappe
from frappe.flow.api import setup
from frappe.flow.permissions import FLOW_USER_ROLE, ensure_flow_role
from frappe.flow.tests.test_permissions import _user
from frappe.tests import IntegrationTestCase


class TestFlowSetup(IntegrationTestCase):
	def setUp(self):
		# start as a site that never connected Anthropic, whatever this one has; undone in tearDown
		frappe.db.delete("Flow Model", {"provider": "anthropic"})
		frappe.db.delete("Flow Provider", {"name": "anthropic"})

	def tearDown(self):
		frappe.db.rollback()

	def test_models_are_named_as_people_know_them(self):
		self.assertEqual(setup._title("claude-sonnet-5-5"), "Claude Sonnet 5.5")
		self.assertEqual(setup._title("gpt-5.4-mini"), "GPT-5.4 mini")
		self.assertEqual(setup._title("anthropic/claude-opus-5-5"), "Claude Opus 5.5")
		self.assertEqual(setup._title("llama3.3:70b"), "llama3.3:70b")

	def test_a_refused_key_saves_nothing(self):
		refused = requests.HTTPError(response=SimpleNamespace(status_code=401))
		with patch.object(setup, "_ask_with_key", side_effect=refused):
			result = setup.connect("anthropic", "sk-ant-wrong-key-000000000000")
		self.assertEqual(result["reason"], "wrong_key")
		self.assertFalse(frappe.db.exists("Flow Provider", "anthropic"))

	def test_a_key_is_checked_where_the_service_needs_one(self):
		# Gemini refuses a bad key with 400; OpenRouter's list is public, so its key is asked
		bad = requests.HTTPError(response=SimpleNamespace(status_code=400))
		with patch.object(setup, "_ask_with_key", side_effect=bad):
			self.assertEqual(setup.connect("gemini", "AIza-bad")["reason"], "wrong_key")
		with patch.object(setup, "_ask_with_key", side_effect=bad) as ask:
			setup.connect("openrouter", "sk-or-bad")
		self.assertEqual(ask.call_args.args[0], "https://openrouter.ai/api/v1/key")

	def test_a_server_of_ones_own_is_saved_at_its_address(self):
		frappe.db.delete("Flow Provider", {"name": "custom_openai"})
		with patch.object(setup.requests, "get") as get:
			self.assertEqual(
				setup.connect("custom_openai", None, "http://models.example.com/v1/"), {"ok": True}
			)
		self.assertEqual(get.call_args.args[0], "http://models.example.com/v1/models")
		self.assertEqual(
			frappe.db.get_value("Flow Provider", "custom_openai", "base_url"), "http://models.example.com/v1"
		)

	def test_a_server_that_refuses_the_key_or_has_no_address_is_not_saved(self):
		frappe.db.delete("Flow Provider", {"name": "custom_openai"})
		refused = requests.HTTPError(response=SimpleNamespace(status_code=401))
		with patch.object(setup.requests, "get") as get:
			get.return_value.raise_for_status.side_effect = refused
			result = setup.connect("custom_openai", "wrong", "https://models.example.com/v1")
		self.assertEqual(result["reason"], "wrong_key")
		self.assertRaises(frappe.ValidationError, setup.connect, "custom_openai", None, "models.example.com")
		self.assertFalse(frappe.db.exists("Flow Provider", "custom_openai"))

	@patch.object(setup, "_ask_with_key")
	def test_a_provider_is_removed_with_its_models(self, _ask):
		setup.connect("anthropic", "sk-ant-good-key-0000000000000")
		with (
			patch.object(setup, "_check", return_value=None),
			patch("frappe.flow.assistant.ensure_builtin_assistant"),
		):
			setup.add_model("anthropic", "claude-haiku-5-5")
		setup.remove_provider("anthropic")
		self.assertFalse(frappe.db.exists("Flow Provider", "anthropic"))
		self.assertFalse(frappe.db.exists("Flow Model", {"provider": "anthropic"}))

	@patch.object(setup, "_ask_with_key")
	def test_a_working_key_saves_the_provider_and_no_model(self, _listed):
		self.assertEqual(setup.connect("anthropic", "sk-ant-good-key-0000000000000"), {"ok": True})
		provider = frappe.get_doc("Flow Provider", "anthropic")
		self.assertEqual(provider.get_password("api_key"), "sk-ant-good-key-0000000000000")
		self.assertFalse(frappe.db.exists("Flow Model", {"provider": "anthropic"}))

	@patch.object(setup, "_ask_with_key")
	def test_a_model_is_saved_only_once_it_answers(self, _listed):
		setup.connect("anthropic", "sk-ant-good-key-0000000000000")
		refusal = setup._refused("not_offered", "Anthropic has no model called claude-nope.")
		with patch.object(setup, "_check", return_value=refusal):
			self.assertEqual(setup.add_model("anthropic", "claude-nope"), {"check": refusal})
		self.assertFalse(frappe.db.exists("Flow Model", {"provider": "anthropic"}))
		with patch.object(setup, "_check", return_value=None):
			self.assertEqual(setup.add_model("anthropic", "anthropic/claude-sonnet-5-5")["enabled"], 1)

	def test_a_service_says_why_in_its_own_words(self):
		wrapped = Exception(
			'litellm.BadRequestError: OpenrouterException - {"error":{"message":"sdfas is not a valid'
			' model ID","code":400}}'
		)
		self.assertEqual(setup.service_message(wrapped), "sdfas is not a valid model ID")
		self.assertEqual(
			setup.service_message(Exception("litellm.APIError: APIError - Overloaded")), "Overloaded"
		)
		# the OpenAI client's words come as a Python dict
		openai_style = Exception(
			"litellm.BadRequestError: OpenAIException - Error code: 400 - {'error': {'message': \"Input"
			" exceeds this deployment's token budget\", 'type': 'invalid_request_error'}}"
		)
		self.assertEqual(setup.service_message(openai_style), "Input exceeds this deployment's token budget")
		escaped = Exception("""Error code: 404 - {'error': {'message': 'Model \\'x\\' isn\\'t "here"'}}""")
		self.assertEqual(setup.service_message(escaped), "Model 'x' isn't \"here\"")
		empty_first = Exception("{'message': '', 'error': {'message': 'Input too long'}}")
		self.assertEqual(setup.service_message(empty_first), "Input too long")

	@patch.object(setup, "_ask_with_key")
	def test_a_model_that_embeds_is_added_as_an_embedding_model_and_kept_out_of_the_chat(self, _ask):
		from frappe.flow.api.api import boot

		setup.connect("anthropic", "sk-ant-good-key-0000000000000")
		chat_refused = setup._refused("failed", "This is not a chat model.")

		# the first run wants one to chat with: no second try
		with patch.object(setup, "_check", return_value=chat_refused) as check:
			self.assertEqual(setup.add_model("anthropic", "vectors-1", for_chat=1)["check"], chat_refused)
		self.assertEqual(check.call_count, 1)

		# elsewhere, one that doesn't chat but embeds is an embedding model, whatever its name
		with patch.object(
			setup, "_check", side_effect=lambda *a, embedding=False: None if embedding else chat_refused
		):
			added = setup.add_model("anthropic", "vectors-1")
		self.assertTrue(added["embedding"])
		self.assertEqual(frappe.db.get_value("Flow Model", added["name"], "embedding"), 1)
		self.assertNotIn(added["name"], [model.name for model in boot()["models"]])

		# one that does neither isn't added, and says why it didn't embed
		embedding_refused = setup._refused("failed", "Input is longer than this model takes.")
		with patch.object(
			setup,
			"_check",
			side_effect=lambda *a, embedding=False: embedding_refused if embedding else chat_refused,
		):
			self.assertEqual(setup.add_model("anthropic", "nothing-1")["check"], embedding_refused)
		self.assertFalse(frappe.db.exists("Flow Model", {"model_id": "anthropic/nothing-1"}))

		# or why it didn't chat, when the service doesn't embed with it or didn't answer
		for embedding_refused in (
			setup._refused("not_offered", "Anthropic doesn't offer this model to your key."),
			setup._refused("unreachable", "Couldn't reach Anthropic from this server."),
		):
			with patch.object(
				setup,
				"_check",
				side_effect=lambda *a, embedding=False: embedding_refused if embedding else chat_refused,
			):
				self.assertEqual(setup.add_model("anthropic", "nothing-1")["check"], chat_refused)

	def test_an_embedding_check_takes_the_route_its_service_embeds_by(self):
		server = ("sk-server", "http://models.example.com/v1")
		with patch("litellm.embedding") as embed:
			self.assertIsNone(setup._check("custom_openai/emb-small", *server, embedding=True))
		self.assertEqual(
			(embed.call_args.kwargs["model"], embed.call_args.kwargs["api_base"]),
			("openai/emb-small", server[1]),
		)
		# a service LiteLLM can't embed with doesn't offer the model for it
		refused = setup._check("anthropic/claude-haiku-5-5", "sk-ant", None, embedding=True)
		self.assertEqual(refused["reason"], "not_offered")

	def test_a_key_that_may_not_list_models_is_kept_for_the_first_model_to_check(self):
		forbidden = requests.HTTPError(response=SimpleNamespace(status_code=403))
		with patch.object(setup, "_ask_with_key", side_effect=forbidden):
			self.assertEqual(setup.connect("anthropic", "sk-ant-restricted-0000000000"), {"ok": True})


SITE_KEY = {"ai_keys": [{"gateway_url": "https://ai.example.com/", "api_key": "grove-key"}]}
# what Grove lists for the key, each model under its vendor
LISTED = ["morph/glm-5.3-flash", "openai/gpt-6-luna", "openai/text-embedding-3-small"]
# makes `import litellm` fail: a Grove site must not load it
NO_LITELLM = {"litellm": None}


class TestSiteKeyProvider(IntegrationTestCase):
	"""A site with a Grove key chats once an admin accepts its notice."""

	def setUp(self):
		frappe.db.delete("Flow Model", {"provider": "grove"})
		frappe.db.delete("Flow Provider", {"name": "grove"})
		ensure_flow_role()
		self.member = _user("flow-site-key-member@example.com", FLOW_USER_ROLE)

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()

	def _accept(self, conf=SITE_KEY, listed=LISTED):
		def gateway(url, headers, timeout):
			self.assertEqual(url, "https://ai.example.com/openai/v1/models")
			response = SimpleNamespace(raise_for_status=lambda: None)
			response.json = lambda: {"data": [{"id": model} for model in listed]}
			return response

		with (
			patch.dict(frappe.conf, conf),
			patch.object(setup.requests, "get", side_effect=gateway) as get,
			patch("frappe.flow.assistant.ensure_builtin_assistant") as assistant,
		):
			result = setup.use_site_key()
		return result, get, assistant

	def test_accepting_adds_grove_with_luna_alone(self):
		result, _get, assistant = self._accept()
		self.assertEqual(result, {"ok": True})
		self.assertTrue(frappe.db.get_value("Flow Provider", "grove", "enabled"))
		self.assertFalse(
			frappe.get_doc("Flow Provider", "grove").get_password("api_key", raise_exception=False)
		)
		models = frappe.get_all("Flow Model", {"provider": "grove"}, ["name", "model_id", "enabled"])
		self.assertEqual(
			[(model.model_id, model.enabled) for model in models], [("grove/openai/gpt-6-luna", 1)]
		)
		# the Assistant chats with it
		assistant.assert_called_once_with(model=models[0].name)

	def test_opening_flow_offers_the_key_to_an_admin_and_adds_nothing(self):
		from frappe.flow.api import boot

		with patch.dict(frappe.conf, SITE_KEY):
			self.assertTrue(boot()["site_key"])
			self.assertFalse(frappe.db.exists("Flow Provider", "grove"))
			with self.set_user(self.member):
				self.assertFalse(boot()["site_key"])
		self.assertFalse(boot()["site_key"], "a site without a key")
		self._accept()
		with patch.dict(frappe.conf, SITE_KEY):
			self.assertFalse(boot()["site_key"], "accepted already")

	def test_only_one_who_may_connect_a_provider_accepts(self):
		frappe.set_user(self.member)
		with self.assertRaises(frappe.PermissionError):
			self._accept()
		self.assertFalse(frappe.db.exists("Flow Provider", "grove"))

	def test_a_key_without_luna_adds_nothing_and_says_so(self):
		result, _get, _assistant = self._accept(listed=["morph/glm-5.3-flash", "gpt-6-luna"])
		self.assertEqual((result["ok"], result["reason"]), (False, "unreachable"))
		self.assertFalse(frappe.db.exists("Flow Provider", "grove"))

	def test_a_second_accept_and_a_site_without_a_key_ask_no_gateway(self):
		self._accept()
		result, get, _assistant = self._accept()
		self.assertEqual(result, {"ok": True})
		get.assert_not_called()
		frappe.db.rollback()
		result, get, _assistant = self._accept({"ai_keys": []})
		self.assertFalse(result["ok"])
		get.assert_not_called()
		self.assertFalse(frappe.db.exists("Flow Provider", "grove"))

	def test_a_gateway_that_does_not_answer_adds_nothing_and_can_be_asked_again(self):
		with (
			patch.dict(frappe.conf, SITE_KEY),
			patch.object(setup.requests, "get", side_effect=requests.ConnectionError),
		):
			self.assertFalse(setup.use_site_key()["ok"])
		self.assertFalse(frappe.db.exists("Flow Provider", "grove"))
		self._accept()
		self.assertTrue(frappe.db.exists("Flow Provider", "grove"))

	def test_another_grove_model_is_checked_with_the_site_key_at_the_gateway(self):
		self._accept()
		with (
			self.set_user("test@example.com"),
			patch.dict(frappe.conf, SITE_KEY),
			patch.object(setup.requests, "post", return_value=SimpleNamespace(ok=True)) as post,
			patch.dict(sys.modules, NO_LITELLM),
		):
			added = setup.add_model("grove", "morph/glm-5.3-flash")

		self.assertEqual(post.call_args.args, ("https://ai.example.com/openai/v1/chat/completions",))
		self.assertEqual(post.call_args.kwargs["headers"], {"Authorization": "Bearer grove-key"})
		self.assertEqual(
			post.call_args.kwargs["json"],
			{
				"model": "morph/glm-5.3-flash",
				"messages": [{"role": "user", "content": "ping"}],
				"max_completion_tokens": 16,
			},
		)
		self.assertEqual((added["model_id"], added["check"]), ("grove/morph/glm-5.3-flash", {"ok": True}))

	def test_a_grove_check_asks_each_api_its_own_way_and_says_why_it_failed(self):
		def answer(status, text=""):
			return SimpleNamespace(ok=status < 400, status_code=status, text=text)

		args = ("grove-key", "https://ai.example.com")
		with patch.object(setup.requests, "post", return_value=answer(200)) as post:
			self.assertIsNone(setup._check("grove/anthropic/claude-sonnet-5-5", *args))
			self.assertEqual(post.call_args.args, ("https://ai.example.com/anthropic/v1/messages",))
			self.assertEqual(
				post.call_args.kwargs["headers"],
				{"x-api-key": "grove-key", "anthropic-version": "2023-06-01"},
			)
			self.assertEqual(
				post.call_args.kwargs["json"],
				{
					"model": "anthropic/claude-sonnet-5-5",
					"messages": [{"role": "user", "content": "ping"}],
					"max_tokens": 16,
				},
			)
			self.assertIsNone(setup._check("grove/openai/text-embedding-3-small", *args, embedding=True))
			self.assertEqual(post.call_args.args, ("https://ai.example.com/openai/v1/embeddings",))
			self.assertEqual(
				post.call_args.kwargs["json"], {"model": "openai/text-embedding-3-small", "input": ["ping"]}
			)

		credit = '{"error": {"message": "key credits exhausted", "type": "billing_error"}}'
		for response, reason in (
			(answer(401), "wrong_key"),
			(answer(403), "not_offered"),
			(answer(404), "not_offered"),
			(answer(503), "unreachable"),
			(answer(504), "unreachable"),
			(answer(402, credit), "no_credit"),
			(answer(400, '{"error": {"message": "bad thing"}}'), "failed"),
		):
			with self.subTest(reason=reason), patch.object(setup.requests, "post", return_value=response):
				self.assertEqual(setup._check("grove/openai/gpt-6-luna", *args)["reason"], reason)
		with patch.object(setup.requests, "post", return_value=answer(500)):
			self.assertEqual(setup._check("grove/openai/gpt-6-luna", *args)["message"], "Error code: 500")
		with patch.object(setup.requests, "post", side_effect=requests.ConnectionError):
			self.assertEqual(setup._check("grove/openai/gpt-6-luna", *args)["reason"], "unreachable")

	def test_a_grove_models_connection_is_tested_at_the_gateway_without_litellm(self):
		self._accept()
		doc = frappe.get_doc("Flow Model", {"provider": "grove"})
		with patch.dict(frappe.conf, SITE_KEY), patch.dict(sys.modules, NO_LITELLM):
			with patch.object(setup.requests, "post", return_value=SimpleNamespace(ok=True)) as post:
				self.assertTrue(doc.test_connection()["ok"])
			self.assertEqual(post.call_args.args, ("https://ai.example.com/openai/v1/chat/completions",))
			refused = SimpleNamespace(ok=False, status_code=401, text="")
			with (
				patch.object(setup.requests, "post", return_value=refused),
				self.assertRaisesRegex(frappe.ValidationError, "didn't accept this key"),
			):
				doc.test_connection()

	def test_two_accepts_at_once_add_grove_once(self):
		self._accept()
		# the other accept checked before this one's rows were there; later checks see them
		exists = frappe.db.exists
		checks = iter([lambda *args, **kwargs: False])
		with patch.object(
			frappe.db, "exists", side_effect=lambda *args, **kwargs: next(checks, exists)(*args, **kwargs)
		):
			self._accept()
		self.assertEqual(frappe.db.count("Flow Model", {"provider": "grove"}), 1)

	def test_a_key_that_just_arrived_is_read_from_the_config_file(self):
		# site config is cached for up to a minute: the key is in the file, not yet in frappe.conf
		with patch.object(frappe, "get_site_config", return_value=SITE_KEY):
			self._accept({"ai_keys": []})
		self.assertTrue(frappe.db.exists("Flow Provider", "grove"))
