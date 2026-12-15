# Copyright (c) 2026, Frappe Technologies and contributors
# License: MIT. See LICENSE

import json
from types import SimpleNamespace
from unittest.mock import patch

import httpx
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

	def test_a_server_saved_under_litellms_names_is_shown_by_its_address(self):
		self.assertEqual(setup._label("custom_openai", "https://gw.example.com/v1"), "gw.example.com")
		self.assertEqual(setup._label("litellm_proxy"), "OpenAI-compatible endpoint")
		self.assertEqual(setup._label("my-server", "https://gw.example.com/v1"), "My-server")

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

	def test_a_server_of_ones_own_is_saved_under_its_name_at_its_address(self):
		frappe.db.delete("Flow Provider", {"name": ("in", ("my-server", "my-claude"))})
		with patch.object(setup.requests, "get") as get:
			result = setup.connect("My-Server", None, "http://models.example.com/v1/", "chat_completions")
		self.assertEqual(result, {"ok": True})
		self.assertEqual(get.call_args.args[0], "http://models.example.com/v1/models")
		self.assertEqual(
			frappe.db.get_value("Flow Provider", "my-server", ["base_url", "api"]),
			("http://models.example.com/v1", "chat_completions"),
		)
		# its models list is asked as the service its API comes from asks
		with patch.object(setup, "_ask_with_key") as ask:
			setup.connect("my-claude", "sk-own", "http://claude.example.com/v1", "anthropic_messages")
			frappe.db.delete("Flow Provider", {"name": "my-claude"})
			# at Anthropic's versioned path whether or not the address has it
			setup.connect("my-claude", "sk-own", "http://claude.example.com", "anthropic_messages")
		self.assertEqual(
			[call.args[0] for call in ask.call_args_list],
			["http://claude.example.com/v1/models", "http://claude.example.com/v1/models"],
		)
		self.assertEqual(ask.call_args.args[1:], ("anthropic", "sk-own"))
		self.assertEqual(frappe.db.get_value("Flow Provider", "my-claude", "api"), "anthropic_messages")

	def test_a_server_that_refuses_the_key_or_has_no_address_or_a_taken_name_is_not_saved(self):
		frappe.db.delete("Flow Provider", {"name": "my-server"})
		refused = requests.HTTPError(response=SimpleNamespace(status_code=401))
		with patch.object(setup.requests, "get") as get:
			get.return_value.raise_for_status.side_effect = refused
			result = setup.connect("my-server", "wrong", "https://models.example.com/v1", "chat_completions")
		self.assertEqual(result["reason"], "wrong_key")
		self.assertRaises(
			frappe.ValidationError, setup.connect, "my-server", None, "models.example.com", "chat_completions"
		)
		self.assertFalse(frappe.db.exists("Flow Provider", "my-server"))
		with patch.object(setup.requests, "get"), self.assertRaisesRegex(frappe.ValidationError, "knows"):
			setup.connect("deepseek", None, "https://models.example.com/v1", "chat_completions")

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

	def test_a_model_held_under_both_of_litellms_names_is_saved_under_each(self):
		holders = ("my-server", "custom_openai", "litellm_proxy")
		for provider in holders:
			api = "chat_completions" if provider == "my-server" else None
			setup._save_provider(provider, None, "https://gw.example.com/v1", api)
		names = [setup._save_model(provider, "qwen-x") for provider in holders]
		self.assertEqual(len(set(names)), 3)
		self.assertEqual(names[2], "litellm_proxy/qwen-x")

	@patch.object(setup, "_ask_with_key")
	def test_a_model_is_saved_only_once_it_answers(self, _listed):
		setup.connect("anthropic", "sk-ant-good-key-0000000000000")
		refusal = setup._refused("not_offered", "Anthropic has no model called claude-nope.")
		with patch.object(setup, "_check", return_value=refusal):
			self.assertEqual(setup.add_model("anthropic", "claude-nope"), {"check": refusal})
		self.assertFalse(frappe.db.exists("Flow Model", {"provider": "anthropic"}))
		with patch.object(setup, "_check", return_value=None):
			self.assertEqual(setup.add_model("anthropic", "anthropic/claude-sonnet-5-5")["enabled"], 1)

	def test_azure_is_asked_at_its_resources_address_and_saved_with_it(self):
		frappe.db.delete("Flow Provider", {"name": "azure"})
		endpoint = "https://acme.openai.azure.com"
		for given in ({"api_key": "key"}, {"base_url": endpoint}):
			with self.assertRaises(frappe.ValidationError):
				setup.connect("azure", **given)
		for status in (401, 403):
			with patch.object(setup.requests, "get") as get:
				refused = requests.HTTPError(response=SimpleNamespace(status_code=status))
				get.return_value.raise_for_status.side_effect = refused
				self.assertEqual(setup.connect("azure", "bad", endpoint)["reason"], "wrong_key")
		with patch.object(setup.requests, "get", side_effect=requests.ConnectionError("down")):
			self.assertEqual(setup.connect("azure", "key", endpoint)["reason"], "unreachable")
		self.assertFalse(frappe.db.exists("Flow Provider", "azure"))
		with patch.object(setup.requests, "get") as get:
			self.assertEqual(setup.connect("Azure", " key ", f"{endpoint}/"), {"ok": True})
		self.assertEqual(get.call_args.args[0], f"{endpoint}/openai/v1/models")
		self.assertEqual(get.call_args.kwargs["headers"], {"api-key": "key"})
		provider = frappe.get_doc("Flow Provider", "azure")
		self.assertEqual((provider.base_url, provider.get_password("api_key")), (endpoint, "key"))
		self.assertFalse(provider.api)
		# a resource without a models list is saved: the first model added checks it
		frappe.db.delete("Flow Provider", {"name": "azure"})
		with patch.object(setup.requests, "get") as get:
			unlisted = requests.HTTPError(response=SimpleNamespace(status_code=404))
			get.return_value.raise_for_status.side_effect = unlisted
			self.assertEqual(setup.connect("azure", "key", endpoint), {"ok": True})
		self.assertTrue(frappe.db.exists("Flow Provider", "azure"))

	@patch.object(setup, "_ask_with_key")
	def test_an_azure_model_is_asked_and_saved_under_its_deployments_own_name(self, _listed):
		frappe.db.delete("Flow Model", {"provider": "azure"})
		frappe.db.delete("Flow Provider", {"name": "azure"})
		with patch.object(setup.requests, "get"):
			setup.connect("azure", "key", "https://acme.openai.azure.com")
		with patch.object(setup, "_check", return_value=None) as check:
			added = setup.add_model("azure", "gpt-5.4", deployment=" prod ")
		self.assertEqual(check.call_args.kwargs["params"], {"deployment": "prod"})
		self.assertEqual(frappe.get_doc("Flow Model", added["name"]).model_params(), {"deployment": "prod"})
		# added again under another name, the saved model takes it
		with patch.object(setup, "_check", return_value=None):
			setup.add_model("azure", "gpt-5.4", deployment="prod-2")
		self.assertEqual(frappe.get_doc("Flow Model", added["name"]).model_params(), {"deployment": "prod-2"})
		# picked again without a name, it is asked under the saved one
		with patch.object(setup, "_check", return_value=None) as check:
			setup.add_model("azure", "gpt-5.4")
		self.assertEqual(check.call_args.kwargs["params"], {"deployment": "prod-2"})
		# a name Azure has no deployment under is named in the refusal: the saved one, or the one given
		refusal = setup._refused("not_offered", "Azure doesn't offer this model to your key.")
		with patch.object(setup, "_check", return_value=refusal):
			of_saved_name = setup.add_model("azure", "gpt-5.4")["check"]
			of_given_name = setup.add_model("azure", "gpt-5.4", deployment="typo")["check"]
		self.assertEqual(of_saved_name["message"], "Azure has no deployment called prod-2.")
		self.assertEqual(of_given_name, setup._refused("not_offered", "Azure has no deployment called typo."))
		# only Azure has deployments
		setup.connect("anthropic", "sk-ant-good-key-0000000000000")
		with patch.object(setup, "_check", return_value=None) as check:
			added = setup.add_model("anthropic", "claude-sonnet-5-5", deployment="prod")
		self.assertIsNone(check.call_args.kwargs["params"])
		self.assertEqual(frappe.get_doc("Flow Model", added["name"]).model_params(), {})

	@patch.object(setup, "_ask_with_key")
	def test_an_azure_embedding_model_deployed_under_another_name_asks_for_it(self, _listed):
		frappe.db.delete("Flow Model", {"provider": "azure"})
		frappe.db.delete("Flow Provider", {"name": "azure"})
		with patch.object(setup.requests, "get"):
			setup.connect("azure", "key", "https://acme.openai.azure.com")
		# Flow can't chat with a model its list lacks, and Azure has no deployment called as it
		unknown = setup._refused("failed", "Flow doesn't know the Azure model `text-embedding-3-small`.")
		unnamed = setup._refused("not_offered", "Azure doesn't offer this model to your key.")

		def no_deployment(*args, embedding=False, params=None):
			return unnamed if embedding else unknown

		with patch.object(setup, "_check", side_effect=no_deployment):
			of_own_name = setup.add_model("azure", "text-embedding-3-small")["check"]
			of_wrong_name = setup.add_model("azure", "text-embedding-3-small", deployment="typo")["check"]
			# a model Flow can chat with keeps its chat's own error
			self.assertEqual(setup.add_model("azure", "gpt-5.4")["check"], unknown)
		# the name may be an embedding model's, or a chat model's Flow's list lacks: both are told
		no_deployment_or_chat = (
			"Azure has no deployment called text-embedding-3-small, and Flow doesn't know "
			"text-embedding-3-small as a chat model."
		)
		self.assertEqual(of_own_name, setup._refused("not_offered", no_deployment_or_chat))
		self.assertEqual(of_wrong_name["message"], "Azure has no deployment called typo.")

		def embeds(*args, embedding=False, params=None):
			return None if embedding else unknown

		with patch.object(setup, "_check", side_effect=embeds):
			added = setup.add_model("azure", "text-embedding-3-small", deployment="embed-prod")
		self.assertTrue(added["embedding"])
		saved = frappe.get_doc("Flow Model", added["name"])
		self.assertEqual(saved.model_params(), {"deployment": "embed-prod"})

	def test_a_service_says_why_in_its_own_words(self):
<<<<<<< HEAD
		wrapped = Exception(
			'litellm.BadRequestError: OpenrouterException - {"error":{"message":"sdfas is not a valid'
			' model ID","code":400}}'
		)
		self.assertEqual(setup._reason(wrapped), "sdfas is not a valid model ID")
		self.assertEqual(setup._reason(Exception("litellm.APIError: APIError - Overloaded")), "Overloaded")
		# the OpenAI client's words come as a Python dict
		openai_style = Exception(
			"litellm.BadRequestError: OpenAIException - Error code: 400 - {'error': {'message': \"Input"
			" exceeds this deployment's token budget\", 'type': 'invalid_request_error'}}"
		)
		self.assertEqual(setup._reason(openai_style), "Input exceeds this deployment's token budget")
		escaped = Exception("""Error code: 404 - {'error': {'message': 'Model \\'x\\' isn\\'t "here"'}}""")
		self.assertEqual(setup._reason(escaped), "Model 'x' isn't \"here\"")
		empty_first = Exception("{'message': '', 'error': {'message': 'Input too long'}}")
		self.assertEqual(setup._reason(empty_first), "Input too long")
=======
		body = '{"error":{"message":"sdfas is not a valid model ID","code":400}}'
		self.assertEqual(setup._reason(body), "sdfas is not a valid model ID")
		self.assertEqual(setup._reason("Overloaded"), "Overloaded")
		# the OpenAI client's words come as a Python dict
		openai_style = (
			"Error code: 400 - {'error': {'message': \"Input exceeds this deployment's token budget\","
			" 'type': 'invalid_request_error'}}"
		)
		self.assertEqual(setup._reason(openai_style), "Input exceeds this deployment's token budget")
		escaped = """Error code: 404 - {'error': {'message': 'Model \\'x\\' isn\\'t "here"'}}"""
		self.assertEqual(setup._reason(escaped), "Model 'x' isn't \"here\"")
		empty_first = "{'message': '', 'error': {'message': 'Input too long'}}"
		self.assertEqual(setup._reason(empty_first), "Input too long")

	def test_a_service_that_asks_to_wait_longer_than_a_check_is_busy_not_unreachable(self):
		from frappe.flow.lib import model as model_lib

		def busy(request):
			return httpx.Response(429, headers={"retry-after": "5"}, json={"error": {"message": "slow down"}})

		_sent, gateway = _gateway(busy)
		with gateway, patch.object(model_lib, "CHECK_TIMEOUT", 0.3):
			refused = setup._check("deepseek/deepseek-v4-pro", "sk-ds", None)
		self.assertEqual(refused["reason"], "failed")
		self.assertIn("try again later", refused["message"])
		# an embedding check tries once, and says what the service said
		_sent, gateway = _gateway(busy)
		with gateway:
			refused = setup._check("mistral/mistral-embed", "sk-mi", None, embedding=True)
		self.assertEqual((refused["reason"], len(_sent)), ("failed", 1))
		# and waits no longer than a check does, whatever the model's own timeout
		timeouts, client = [], httpx.Client

		def waiting(**kwargs):
			timeouts.append(kwargs["timeout"])
			return client(transport=httpx.MockTransport(busy))

		with patch.object(httpx, "Client", waiting):
			setup._check("mistral/mistral-embed", "sk-mi", None, embedding=True, params={"timeout": 300})
		self.assertEqual(timeouts, [20])

	def test_a_model_is_checked_by_the_flow_servers_own_client(self):
		def answer(request):
			if request.url.path.endswith("/embeddings"):
				return httpx.Response(200, json={"data": [{"index": 0, "embedding": [0.1]}]})
			return httpx.Response(200, text=CHAT_ANSWER)

		sent, gateway = _gateway(answer)
		with gateway:
			self.assertIsNone(setup._check("deepseek/deepseek-v4-pro", "sk-ds", None))
			self.assertIsNone(setup._check("mistral/mistral-embed", "sk-mi", None, embedding=True))
		self.assertEqual(str(sent[0].url), "https://api.deepseek.com/chat/completions")
		self.assertEqual(sent[0].headers["authorization"], "Bearer sk-ds")
		self.assertEqual(str(sent[1].url), "https://api.mistral.ai/v1/embeddings")
		self.assertEqual(json.loads(sent[1].content), {"model": "mistral-embed", "input": ["ping"]})
		# a model Flow can't call says why
		self.assertEqual(setup._check("my-server/qwen3", None, None)["reason"], "failed")
>>>>>>> a2b6d95 (feat(flow): drop litellm from Frappe's Flow)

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
			setup,
			"_check",
			side_effect=lambda *a, embedding=False, params=None: None if embedding else chat_refused,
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
			side_effect=lambda *a, embedding=False, params=None: embedding_refused
			if embedding
			else chat_refused,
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
				side_effect=lambda *a, embedding=False, params=None: embedding_refused
				if embedding
				else chat_refused,
			):
				self.assertEqual(setup.add_model("anthropic", "nothing-1")["check"], chat_refused)

	def test_an_embedding_check_asks_a_server_of_ones_own_at_its_address(self):
		server = ("sk-server", "http://models.example.com/v1")
		vectors = {"data": [{"index": 0, "embedding": [0.1]}]}
		sent, gateway = _gateway(lambda request: httpx.Response(200, json=vectors))
		with gateway:
			self.assertIsNone(setup._check("custom_openai/emb-small", *server, embedding=True))
		self.assertEqual(str(sent[0].url), "http://models.example.com/v1/embeddings")
		self.assertEqual(json.loads(sent[0].content), {"model": "emb-small", "input": ["ping"]})
		# a service Flow can't embed with doesn't offer the model for it
		refused = setup._check("anthropic/claude-haiku-5-5", "sk-ant", None, embedding=True)
		self.assertEqual(refused["reason"], "not_offered")

	def test_a_key_that_may_not_list_models_is_kept_for_the_first_model_to_check(self):
		forbidden = requests.HTTPError(response=SimpleNamespace(status_code=403))
		with patch.object(setup, "_ask_with_key", side_effect=forbidden):
			self.assertEqual(setup.connect("anthropic", "sk-ant-restricted-0000000000"), {"ok": True})


SITE_KEY = {"ai_keys": [{"gateway_url": "https://ai.example.com/", "api_key": "grove-key"}]}
# what Grove lists for the key, each model under its vendor
LISTED = ["morph/glm-5.3-flash", "openai/gpt-6-luna", "openai/text-embedding-3-small"]
# a one-word answer in each API's stream
CHAT_ANSWER = 'data: {"choices": [{"delta": {"content": "ok"}, "finish_reason": "stop"}]}\n\ndata: [DONE]\n\n'
CLAUDE_ANSWER = "".join(
	f"event: {event['type']}\ndata: {json.dumps(event)}\n\n"
	for event in (
		{
			"type": "message_start",
			"message": {"id": "msg_1", "usage": {"input_tokens": 1, "output_tokens": 1}},
		},
		{"type": "message_delta", "delta": {"stop_reason": "end_turn"}, "usage": {"output_tokens": 1}},
		{"type": "message_stop"},
	)
)


def _gateway(answer):
	"""The flow server's HTTP clients, answered by `answer(request)`; the requests sent are kept."""
	sent = []

	def handler(request):
		sent.append(request)
		return answer(request)

	transport = httpx.MockTransport(handler)
	async_client, client = httpx.AsyncClient, httpx.Client
	clients = patch.multiple(
		httpx,
		AsyncClient=lambda **kwargs: async_client(transport=transport),
		Client=lambda **kwargs: client(transport=transport),
	)
	return sent, clients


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
		sent, gateway = _gateway(lambda request: httpx.Response(200, text=CHAT_ANSWER))
		with (
			self.set_user("test@example.com"),
			patch.dict(frappe.conf, SITE_KEY),
			gateway,
		):
			added = setup.add_model("grove", "morph/glm-5.3-flash")

		self.assertEqual(str(sent[-1].url), "https://ai.example.com/openai/v1/chat/completions")
		self.assertEqual(sent[-1].headers["authorization"], "Bearer grove-key")
		body = json.loads(sent[-1].content)
		self.assertEqual(
			(body["model"], body["messages"][-1], body["max_completion_tokens"]),
			("morph/glm-5.3-flash", {"role": "user", "content": "ping"}, 16),
		)
		self.assertEqual((added["model_id"], added["check"]), ("grove/morph/glm-5.3-flash", {"ok": True}))

	def test_a_grove_check_asks_each_api_its_own_way_and_says_why_it_failed(self):
		args = ("grove-key", "https://ai.example.com")
		sent, gateway = _gateway(lambda request: httpx.Response(200, text=CLAUDE_ANSWER))
		with gateway:
			self.assertIsNone(setup._check("grove/anthropic/claude-sonnet-5-5", *args))
		self.assertEqual(str(sent[-1].url), "https://ai.example.com/anthropic/v1/messages")
		self.assertEqual(sent[-1].headers["x-api-key"], "grove-key")
		body = json.loads(sent[-1].content)
		self.assertEqual((body["model"], body["max_tokens"]), ("anthropic/claude-sonnet-5-5", 16))
		embedding = {"data": [{"index": 0, "embedding": [0.1, 0.2]}]}
		sent, gateway = _gateway(lambda request: httpx.Response(200, json=embedding))
		with gateway:
			self.assertIsNone(setup._check("grove/openai/text-embedding-3-small", *args, embedding=True))
		self.assertEqual(str(sent[-1].url), "https://ai.example.com/openai/v1/embeddings")
		self.assertEqual(
			json.loads(sent[-1].content), {"model": "openai/text-embedding-3-small", "input": ["ping"]}
		)

		credit = '{"error": {"message": "key credits exhausted", "type": "billing_error"}}'
		for status, text, reason in (
			(401, "", "wrong_key"),
			(403, "", "not_offered"),
			(404, "", "not_offered"),
			(503, "", "unreachable"),
			(504, "", "unreachable"),
			(402, credit, "no_credit"),
			(400, '{"error": {"message": "bad thing"}}', "failed"),
			# a 400 about the params is no answer, whatever it names
			(400, '{"error": {"message": "Unsupported parameter: max_tokens"}}', "failed"),
			# a 400 is the service's answer, even when it names a timeout
			(400, '{"error": {"message": "Unknown parameter: request_timeout"}}', "failed"),
			# Gemini and xAI refuse a bad key with a 400
			(400, '{"error": {"message": "API key not valid. Please pass a valid API key."}}', "wrong_key"),
			(400, '{"error": "Incorrect API key provided: xa***z."}', "wrong_key"),
		):
			_sent, gateway = _gateway(
				lambda request, status=status, text=text: httpx.Response(status, text=text)
			)
			with self.subTest(reason=reason, status=status), gateway:
				self.assertEqual(setup._check("grove/openai/gpt-6-luna", *args)["reason"], reason)
		_sent, gateway = _gateway(
			lambda request: httpx.Response(400, text='{"error": {"message": "bad thing"}}')
		)
		with gateway:
			self.assertEqual(setup._check("grove/openai/gpt-6-luna", *args)["message"], "bad thing")

		def down(request):
			raise httpx.ConnectError("down")

		_sent, gateway = _gateway(down)
		with gateway:
			self.assertEqual(setup._check("grove/openai/gpt-6-luna", *args)["reason"], "unreachable")

	def test_a_grove_models_connection_is_tested_at_the_gateway(self):
		self._accept()
		doc = frappe.get_doc("Flow Model", {"provider": "grove"})
		with patch.dict(frappe.conf, SITE_KEY):
			sent, gateway = _gateway(lambda request: httpx.Response(200, text=CHAT_ANSWER))
			with gateway:
				self.assertTrue(doc.test_connection()["ok"])
			self.assertEqual(str(sent[-1].url), "https://ai.example.com/openai/v1/chat/completions")
			_sent, gateway = _gateway(lambda request: httpx.Response(401))
			with gateway, self.assertRaisesRegex(frappe.ValidationError, "didn't accept this key"):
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
