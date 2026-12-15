# Copyright (c) 2026, Frappe Technologies and contributors
# License: MIT. See LICENSE

"""Connecting an AI service, from Flow's first run or its Models settings. The key is checked with
the service before it is saved, so a bad key is caught at setup and not in the first chat. No model
is added with it: each is picked, and asked one message when it is."""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import urlparse

import requests

import frappe
from frappe import _
from frappe.utils import escape_html, sbool

# Beside the site, a model server needs no key
OLLAMA_URL = "http://localhost:11434"
OLLAMA_PROVIDER = "ollama_chat"

AZURE_PROVIDER = "azure"

# what a service says when the account, not the key, is the problem
NO_CREDIT = ("credit balance", "insufficient_quota", "billing", "payment required", "quota")
# and when it has no model by that name
NO_MODEL = ("not a valid model", "model_not_found", "does not exist", "invalid model", "unknown model")
# the one Grove model that works today, the one a site with a Grove key starts with
GROVE_MODEL = "openai/gpt-6-luna"  # as Grove lists it, under its vendor
# where a key is checked when the models list doesn't need one
KEY_URLS = {"openrouter": "https://openrouter.ai/api/v1/key"}
CONNECT_DOCTYPES = ("Flow Provider", "Flow Model")


@frappe.whitelist()
def setup_options() -> dict[str, Any]:
	"""What the first run offers beyond the listed services: a model server running beside the site."""
	_check_can_connect()
	return {"ollama": _ollama_models()}


@frappe.whitelist(methods=["POST"])
def connect(
	provider: str, api_key: str | None = None, base_url: str | None = None, api: str | None = None
) -> dict[str, Any]:
	"""Check `api_key` with `provider` by asking for its models, then save the provider. A key the
	service refuses saves nothing and says why: `wrong_key` or `unreachable`. A server of one's own
	is named `provider` by the admin and speaks `api` at `base_url`, its key optional. Azure is
	asked at `base_url`, the resource's own address."""
	_check_can_connect()
	provider = (provider or "").strip().lower()
	api_key = (api_key or "").strip() or None
	base_url = (base_url or "").strip().rstrip("/") or None
	api = (api or "").strip() or None

	if provider == "ollama" and not api:
		provider, base_url = OLLAMA_PROVIDER, OLLAMA_URL
		if not _ollama_models():
			return _refused("unreachable", _("Ollama isn't answering on this server any more."))
	elif provider == AZURE_PROVIDER and not api:
		if refused := _azure_refusal(api_key, base_url):
			return refused
	elif api:
		parsed = urlparse(base_url or "")
		if parsed.scheme not in ("http", "https") or not parsed.netloc:
			frappe.throw(_("Enter the server's address, starting with http:// or https://."))
		base_url = base_url.removesuffix("/models")
		# Anthropic's API keeps its version out of the base, as its client does
		listed = (
			f"{base_url.removesuffix('/v1')}/v1/models"
			if api == "anthropic_messages"
			else f"{base_url}/models"
		)
		try:
			if api_key:  # asked as the service its API comes from is asked
				lister = {"anthropic_messages": "anthropic", "gemini": "gemini"}.get(api, "")
				_ask_with_key(listed, lister, api_key)
			else:
				requests.get(listed, timeout=10).raise_for_status()
		except requests.HTTPError as e:
			# Gemini answers a bad key with 400
			refusals = (400, 401, 403) if api == "gemini" else (401, 403)
			if e.response is not None and e.response.status_code in refusals:
				return _refused("wrong_key", _("{0} didn't accept this key.").format(_label(provider)))
			# a server without a models list: the first model added checks it
		except requests.RequestException:
			return _refused("unreachable", _("Couldn't reach {0} from this server.").format(_label(provider)))
	else:
		from flow_harness.model.discovery import MODEL_ENDPOINTS

		if provider not in MODEL_ENDPOINTS:
			frappe.throw(_("Flow can't connect {0} here. Add it in Settings.").format(escape_html(provider)))
		if not api_key:
			frappe.throw(_("Paste the key first."))
		base_url = None
		try:
			_ask_with_key(KEY_URLS.get(provider, MODEL_ENDPOINTS[provider]), provider, api_key)
		except requests.HTTPError as e:
			# Gemini and xAI answer a bad key with 400. A 403 is a key the service knows that may not
			# list models (an OpenAI key restricted to chat): the first model added checks it
			if e.response is not None and e.response.status_code in (400, 401):
				return _refused("wrong_key", _("{0} didn't accept this key.").format(_label(provider)))
			# a service without a list to ask: the first model added checks the key
		except requests.RequestException:
			return _refused("unreachable", _("Couldn't reach {0} from this server.").format(_label(provider)))

	_save_provider(provider, api_key, base_url, api)
	return {"ok": True}


@frappe.whitelist(methods=["POST"])
def use_site_key() -> dict[str, Any]:
	"""Add Grove with the site's key, once its notice is accepted."""
	from frappe.flow.lib.model import SITE_PROVIDER

	_check_can_connect()
	if add_site_provider():
		return {"ok": True}
	return _refused("unreachable", _("Couldn't reach {0} from this server.").format(_label(SITE_PROVIDER)))


@frappe.whitelist()
def services() -> dict[str, Any]:
	"""The Models tab: each provider with its models, and the models that carry a key of their own.
	For those who may change models; the rest pick one in the chat."""
	frappe.has_permission("Flow Model", "write", throw=True)
	providers = frappe.get_list(
		"Flow Provider", fields=["name", "enabled", "base_url"], order_by="creation asc"
	)
	models = frappe.get_list(
		"Flow Model",
		fields=["name", "title", "model_id", "provider", "enabled", "embedding"],
		order_by="creation asc",
	)
	result = []
	for provider in providers:
		own = [model for model in models if model.provider == provider.name]
		result.append(
			{
				**provider,
				"label": _label(provider.name, provider.base_url),
				"models": own,
			}
		)
	listed = {provider.name for provider in providers}
	return {"services": result, "other": [model for model in models if model.provider not in listed]}


@frappe.whitelist(methods=["POST"])
def add_model(
	provider: str, model_id: str, for_chat: bool = False, deployment: str | None = None
) -> dict[str, Any]:
	"""One of `provider`'s models, named as people know it, saved once it answers one message (one
	saved already is switched on). One that doesn't is not saved, and its `check` says why. An
	Azure `deployment` named otherwise than its model is asked, and saved in the Extra Params."""
	from flow_harness.model.catalog import model_facts

	from frappe.flow.lib.model import SITE_PROVIDER, site_credentials

	frappe.has_permission("Flow Model", "create", throw=True)
	model = model_id.strip().removeprefix(f"{provider}/")
	service = frappe.get_doc("Flow Provider", provider)
	service.check_permission("read")
	api_key, base_url = service.get_password("api_key", raise_exception=False), service.base_url
	if provider == SITE_PROVIDER:  # Grove's key and gateway are in site config
		credentials = site_credentials()
		api_key, base_url = credentials["api_key"], credentials["base_url"]
	args = (f"{provider}/{model}", api_key, base_url)
	params = None
	if provider == AZURE_PROVIDER:
		deployment = (deployment or "").strip() or _saved_deployment(f"{provider}/{model}")
		params = {"deployment": deployment} if deployment else None
	# one that doesn't chat may embed, whatever its name; the first run
	# wants one to chat with
	refused, embedding = _check(*args, params=params), False
	if refused and refused["reason"] in ("not_offered", "failed") and not sbool(for_chat):
<<<<<<< HEAD
<<<<<<< HEAD
		embedding_refused = _check(*args, embedding=True)
		embedding = not embedding_refused
		if embedding_refused and embedding_refused["reason"] == "failed":
			refused = embedding_refused  # an embedding model's own error says more than its chat's
=======
		embedding = not _check(*args, embedding=True, params=params)
>>>>>>> 860d078 (feat(flow): connect Azure in Frappe's Flow)
=======
		embedding_refused = _check(*args, embedding=True, params=params)
		embedding = not embedding_refused
<<<<<<< HEAD
		if embedding_refused and embedding_refused["reason"] == "failed":
			refused = embedding_refused  # an embedding model's own error says more than its chat's
>>>>>>> afdd7ea (fix(flow): fit the LiteLLM removal to develop's moved settings and embedding checks)
=======
		if embedding_refused:
			# Flow can't ask an Azure model its list lacks to chat, and Azure has no deployment
			# called as it to embed with
			lacks_deployment = (
				provider == AZURE_PROVIDER
				and model_facts(f"{provider}/{model}") is None
				and embedding_refused["reason"] == "not_offered"
			)
			if embedding_refused["reason"] == "failed":
				refused = embedding_refused  # an embedding model's own error says more than its chat's
			elif lacks_deployment:
				message = _("{0} has no deployment called {1}, and Flow doesn't know {1} as a chat model.")
				refused = _refused("not_offered", message.format(_label(provider), model))
>>>>>>> 3df25a2 (fix(flow): ask for the deployment of an Azure embedding model named otherwise)
	if refused and not embedding:
		if params and refused["reason"] == "not_offered":
			message = _("{0} has no deployment called {1}.").format(_label(provider), deployment)
			refused = _refused("not_offered", message)
		return {"check": refused}
	name = _save_model(provider, model, embedding, params)
	saved = frappe.db.get_value("Flow Model", name, ["name", "title", "model_id", "enabled"], as_dict=True)
	return {**saved, "embedding": embedding, "check": {"ok": True}}


@frappe.whitelist(methods=["POST"])
def remove_provider(provider: str) -> None:
	"""A provider and its models, all or none: a model still in use stops it whole."""
	for name in frappe.get_all("Flow Model", {"provider": provider}, pluck="name"):
		frappe.delete_doc("Flow Model", name)
	frappe.delete_doc("Flow Provider", provider)


def offers_site_key() -> bool:
	"""Whether the first run offers the site's Grove key."""
	from frappe.flow.lib.model import SITE_PROVIDER, site_key

	return can_connect() and not frappe.db.exists("Flow Provider", SITE_PROVIDER) and bool(site_key())


def add_site_provider() -> bool:
	"""Add the Grove provider and its model. False when it can't."""
	from frappe.flow.lib.model import SITE_PROVIDER, site_key

	if frappe.db.exists("Flow Provider", SITE_PROVIDER):
		return True
	key = site_key()
	if not key:
		return False
	try:
		response = requests.get(
			f"{key['gateway_url'].rstrip('/')}/openai/v1/models",
			headers={"Authorization": f"Bearer {key['api_key']}"},
			timeout=10,
		)
		response.raise_for_status()
		listed = GROVE_MODEL in [row["id"] for row in response.json()["data"]]
	except (requests.RequestException, ValueError, KeyError, TypeError):
		frappe.logger("flow").warning("Grove did not list its models", exc_info=True)
		listed = False
	if not listed:
		return False
	frappe.db.savepoint("site_provider")
	try:
		frappe.get_doc({"doctype": "Flow Provider", "provider": SITE_PROVIDER, "enabled": 1}).insert()
	except frappe.DuplicateEntryError:
		frappe.db.rollback(save_point="site_provider")
		return True  # another admin added it
	title = _title(GROVE_MODEL)
	if frappe.db.exists("Flow Model", title):
		title = f"{title} ({_label(SITE_PROVIDER)})"
	frappe.get_doc(
		{
			"doctype": "Flow Model",
			"title": title,
			"provider": SITE_PROVIDER,
			"model_id": GROVE_MODEL,
			"enabled": 1,
		}
	).insert()
	return True


def can_connect() -> bool:
	"""Whether the user may connect an AI service, as Flow's first run does."""
	return all(frappe.has_permission(doctype, "create") for doctype in CONNECT_DOCTYPES)


def _check_can_connect() -> None:
	for doctype in CONNECT_DOCTYPES:
		frappe.has_permission(doctype, "create", throw=True)


def _refused(reason: str, message: str) -> dict[str, Any]:
	return {"ok": False, "reason": reason, "message": message}


def _label(provider: str, base_url: str | None = None) -> str:
	"""A service as people name it; a server of one's own by the name it was given, or under
	LiteLLM's names for one, by its address."""
	if provider in ("custom_openai", "litellm_proxy"):
		return urlparse(base_url).netloc if base_url else _("OpenAI-compatible endpoint")
	return {
		"openai": "OpenAI",
		"xai": "xAI",
		"deepseek": "DeepSeek",
		"openrouter": "OpenRouter",
		OLLAMA_PROVIDER: "Ollama",
	}.get(provider, provider.capitalize())


def _ask_with_key(url: str, provider: str, api_key: str) -> None:
	"""Ask the service at `url` with the key; raises when it refuses."""
	params: dict[str, Any] = {}
	if provider == "anthropic":
		headers = {"x-api-key": api_key, "anthropic-version": "2023-06-01"}
		params = {"limit": 1000}
	elif provider == "gemini":
		headers = {"x-goog-api-key": api_key}
		params = {"pageSize": 1000}
	else:
		headers = {"Authorization": f"Bearer {api_key}"}
	requests.get(url, headers=headers, params=params, timeout=10).raise_for_status()


def _azure_refusal(api_key: str | None, base_url: str | None) -> dict[str, Any] | None:
	"""Why the Azure resource at `base_url` refuses the key; None when it takes it."""
	from flow_harness.model.providers.azure import KEY_HEADER, openai_base

	parsed = urlparse(base_url or "")
	if parsed.scheme not in ("http", "https") or not parsed.netloc:
		frappe.throw(_("Enter your Azure resource's endpoint, starting with http:// or https://."))
	if not api_key:
		frappe.throw(_("Paste the key first."))
	label = _label(AZURE_PROVIDER)
	try:
		url = f"{openai_base(base_url)}/models"
		requests.get(url, headers={KEY_HEADER: api_key}, timeout=10).raise_for_status()
	except requests.HTTPError as e:
		if e.response is not None and e.response.status_code in (401, 403):
			return _refused("wrong_key", _("{0} didn't accept this key.").format(label))
		# a resource without a models list: the first model added checks it
	except requests.RequestException:
		return _refused("unreachable", _("Couldn't reach {0} from this server.").format(label))
	return None


def _ollama_models() -> list[str]:
	"""The models an Ollama beside the site has pulled; none when it isn't running."""
	try:
		response = requests.get(f"{OLLAMA_URL}/api/tags", timeout=0.5)
		response.raise_for_status()
		return [row["name"] for row in response.json().get("models", []) if row.get("name")]
	except (requests.RequestException, ValueError, KeyError):
		return []


def _check(
	model_id: str,
	api_key: str | None,
	base_url: str | None,
	embedding: bool = False,
	params: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
	"""A one-message call to the model, or one input to embed: None when it answers, else why it
	didn't."""
	from flow_harness.model import ProviderError

	from frappe.flow.lib.model import ping_model

	provider, _sep, model = model_id.partition("/")
<<<<<<< HEAD
	# a Grove model is behind its gateway's API
	route, base_url = litellm_route(model_id, base_url, embedding)
	if provider == SITE_PROVIDER:
		return check_grove(route, api_key, base_url, embedding)  # a Grove site never loads LiteLLM

	import litellm

	kwargs: dict[str, Any] = {"model": route, "api_key": api_key, "timeout": 20}
	if base_url:
		kwargs["api_base"] = base_url
	try:
		if embedding:
			litellm.embedding(**kwargs, input=["ping"])
		else:
			litellm.completion(**kwargs, messages=[{"role": "user", "content": "ping"}], max_tokens=16)
	except litellm.AuthenticationError:
		return _refused("wrong_key", _("{0} didn't accept this key.").format(_label(provider)))
	except (litellm.APIConnectionError, litellm.Timeout, litellm.ServiceUnavailableError):
		return _refused("unreachable", _("Couldn't reach {0} from this server.").format(_label(provider)))
	except (litellm.NotFoundError, litellm.PermissionDeniedError, litellm.LiteLLMUnknownProvider):
		return _refused(
			"not_offered", _("{0} doesn't offer this model to your key.").format(_label(provider))
		)
	except Exception as e:
		return _refusal_in(e, provider, model)
=======
	label = _label(provider)
	try:
		ping_model(model_id, api_key, base_url, params=params, embedding=embedding)
	except ProviderError as e:
		if e.status_code == 401 or (e.kind == "auth" and e.status_code != 403) or _bad_key(e.detail):
			return _refused("wrong_key", _("{0} didn't accept this key.").format(label))
		if e.status_code in (403, 404):
			return _refused("not_offered", _("{0} doesn't offer this model to your key.").format(label))
		# a refusal whose words say "timeout" is still the service's answer
		unanswered = e.status_code is None and e.kind in ("transport", "timeout")
		if unanswered or e.status_code in (408, 502, 503, 504):
			return _refused("unreachable", _("Couldn't reach {0} from this server.").format(label))
		return _refusal_in(e.detail, provider, model)
	except TimeoutError:
		return _refused("unreachable", _("Couldn't reach {0} from this server.").format(label))
	except ValueError as e:
<<<<<<< HEAD
		return _refused("failed", str(e)[:300])
>>>>>>> a2b6d95 (feat(flow): drop litellm from Frappe's Flow)
=======
		# a model Flow can't embed with is not offered for it: its chat's error stands
		return _refused("not_offered" if embedding else "failed", str(e)[:300])
>>>>>>> afdd7ea (fix(flow): fit the LiteLLM removal to develop's moved settings and embedding checks)
	return None


def _bad_key(text: str) -> bool:
	"""Gemini and xAI refuse a bad key with a 400 that says so."""
	lowered = text.lower()
	return "api key" in lowered and any(sign in lowered for sign in ("not valid", "invalid", "incorrect"))


def _refusal_in(text: str, provider: str, model: str) -> dict[str, Any]:
	"""Why a call failed, read from the service's own words."""
	lowered = text.lower()
	if any(sign in lowered for sign in NO_CREDIT):
		return _refused("no_credit", _("This {0} account is out of credit.").format(_label(provider)))
	if any(sign in lowered for sign in NO_MODEL):
		return _refused("not_offered", _("{0} has no model called {1}.").format(_label(provider), model))
	return _refused("failed", _reason(text))


<<<<<<< HEAD
def _reason(e: Exception) -> str:
	"""A service's own message, not LiteLLM's wrapping of it: the `message` of its JSON or dict,
	else the text without its exception names."""
	text = str(e)
	for found in re.finditer(r"""["']message["']\s*:\s*(["'])((?:\\.|(?!\1).)*)\1""", text):
		if found.group(2):
			return re.sub(r"""\\(["'])""", r"\1", found.group(2))[:300]
	return re.sub(r"^litellm\.\w+:\s*(\w+\s+-\s+)?", "", text)[:300] or type(e).__name__
=======
def _reason(text: str) -> str:
	"""A service's own message: the `message` of its JSON or dict, else the text."""
	for found in re.finditer(r"""["']message["']\s*:\s*(["'])((?:\\.|(?!\1).)*)\1""", text):
		if found.group(2):
			return re.sub(r"""\\(["'])""", r"\1", found.group(2))[:300]
	return text[:300]
>>>>>>> a2b6d95 (feat(flow): drop litellm from Frappe's Flow)


def _save_provider(provider: str, api_key: str | None, base_url: str | None, api: str | None) -> None:
	doc = (
		frappe.get_doc("Flow Provider", provider)
		if frappe.db.exists("Flow Provider", provider)
		else frappe.new_doc("Flow Provider", provider=provider)
	)
	doc.update({"enabled": 1, "api_key": api_key, "base_url": base_url, "api": api})
	doc.save()


def _saved_deployment(model_id: str) -> str | None:
	"""The deployment a saved Azure model is asked under, if it has another name."""
	if name := frappe.db.get_value("Flow Model", {"model_id": model_id}):
		return frappe.get_doc("Flow Model", name).model_params().get("deployment")
	return None


def _save_model(
	provider: str, model: str, embedding: bool = False, params: dict[str, Any] | None = None
) -> str:
	"""The Flow Model for `model`, saved once: a second connection keeps the first one's. `params`
	are the Extra Params the model answered with."""
	model_id = f"{provider}/{model}"
	if name := frappe.db.get_value("Flow Model", {"model_id": model_id}):
		frappe.has_permission("Flow Model", "write", doc=name, throw=True)
		doc = frappe.get_doc("Flow Model", name)
		values = {"enabled": 1, "embedding": embedding}
		if params:
			values["extra_params"] = frappe.as_json({**doc.model_params(), **params})
		doc.db_set(values)
		return name
	title = _title(model)
	if frappe.db.exists("Flow Model", title):
		title = f"{title} ({_label(provider)})"
	if frappe.db.exists("Flow Model", title):
		title = model_id
	doc = frappe.new_doc(
		"Flow Model",
		title=title,
		provider=provider,
		model_id=model,
		enabled=1,
		embedding=embedding,
		extra_params=frappe.as_json(params) if params else None,
	)
	doc.insert()
	return doc.name


def _title(model: str) -> str:
	"""claude-sonnet-5-5 → Claude Sonnet 5.5, gpt-5.4-mini → GPT-5.4 mini, llama3.3:70b as it is."""
	name = model.rpartition("/")[2]
	if ":" in name:
		return name
	name = re.sub(r"(?<=\d)-(?=\d(?:\D|$))", ".", name)  # 5-5 → 5.5
	if name.startswith("gpt-"):
		head, _sep, rest = name[4:].partition("-")
		return f"GPT-{head} {rest.replace('-', ' ')}".strip()
	return " ".join(part if part[:1].isdigit() else part.capitalize() for part in name.split("-"))
