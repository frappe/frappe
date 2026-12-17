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
# a server of one's own, reached at its address through the OpenAI API
SERVER_PROVIDER = "custom_openai"

# what a service says when the account, not the key, is the problem
NO_CREDIT = ("credit balance", "insufficient_quota", "billing", "payment required", "quota")
# and when it has no model by that name
NO_MODEL = ("not a valid model", "model_not_found", "does not exist", "invalid model", "unknown model")
# the one Grove model that works today, the one a site with a Grove key starts with
GROVE_MODEL = "openai/gpt-6-luna"  # as Grove lists it, under its vendor
# where a key is checked when the models list doesn't need one
KEY_URLS = {"openrouter": "https://openrouter.ai/api/v1/key"}
CONNECT_DOCTYPES = ("Flow Provider", "Flow Model")


@frappe.whitelist(methods=["GET", "POST"])
def setup_options() -> dict[str, Any]:
	"""What the first run offers beyond the listed services: a model server running beside the site."""
	_check_can_connect()
	return {"ollama": _ollama_models()}


@frappe.whitelist(methods=["POST"])
def connect(provider: str, api_key: str | None = None, base_url: str | None = None) -> dict[str, Any]:
	"""Check `api_key` with `provider` by asking for its models, then save the provider. A key the
	service refuses saves nothing and says why: `wrong_key` or `unreachable`. A server of one's own
	is `custom_openai` at `base_url`, its key optional."""
	_check_can_connect()
	provider = (provider or "").strip().lower()
	api_key = (api_key or "").strip() or None
	base_url = (base_url or "").strip().rstrip("/") or None

	if provider == "ollama":
		provider, base_url = OLLAMA_PROVIDER, OLLAMA_URL
		if not _ollama_models():
			return _refused("unreachable", _("Ollama isn't answering on this server any more."))
	elif provider == SERVER_PROVIDER:
		parsed = urlparse(base_url or "")
		if parsed.scheme not in ("http", "https") or not parsed.netloc:
			frappe.throw(_("Enter the server's address, starting with http:// or https://."))
		base_url = base_url.removesuffix("/models")
		try:
			headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
			requests.get(f"{base_url}/models", headers=headers, timeout=10).raise_for_status()
		except requests.HTTPError as e:
			if e.response is not None and e.response.status_code in (401, 403):
				return _refused(
					"wrong_key", _("{0} didn't accept this key.").format(_label(provider, base_url))
				)
			# a server without a models list: the first model added checks it
		except requests.RequestException:
			return _refused(
				"unreachable", _("Couldn't reach {0} from this server.").format(_label(provider, base_url))
			)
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

	_save_provider(provider, api_key, base_url)
	return {"ok": True}


@frappe.whitelist(methods=["POST"])
def use_site_key() -> dict[str, Any]:
	"""Add Grove with the site's key, once its notice is accepted."""
	from frappe.flow.lib.model import SITE_PROVIDER

	_check_can_connect()
	if add_site_provider():
		return {"ok": True}
	return _refused("unreachable", _("Couldn't reach {0} from this server.").format(_label(SITE_PROVIDER)))


@frappe.whitelist(methods=["GET", "POST"])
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
def add_model(provider: str, model_id: str, for_chat: bool = False) -> dict[str, Any]:
	"""One of `provider`'s models, named as people know it, saved once it answers one message (one
	saved already is switched on). One that doesn't is not saved, and its `check` says why."""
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
	# one that doesn't chat may embed, whatever its name or LiteLLM knows of it; the first run
	# wants one to chat with
	refused, embedding = _check(*args), False
	if refused and refused["reason"] in ("not_offered", "failed") and not sbool(for_chat):
		embedding_refused = _check(*args, embedding=True)
		embedding = not embedding_refused
		if embedding_refused and embedding_refused["reason"] == "failed":
			refused = embedding_refused  # an embedding model's own error says more than its chat's
	if refused and not embedding:
		return {"check": refused}
	name = _save_model(provider, model, embedding)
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
	"""A service as people name it; a server of one's own by its address."""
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


def _ollama_models() -> list[str]:
	"""The models an Ollama beside the site has pulled; none when it isn't running."""
	try:
		response = requests.get(f"{OLLAMA_URL}/api/tags", timeout=0.5)
		response.raise_for_status()
		return [row["name"] for row in response.json().get("models", []) if row.get("name")]
	except (requests.RequestException, ValueError, KeyError):
		return []


def _check(
	model_id: str, api_key: str | None, base_url: str | None, embedding: bool = False
) -> dict[str, Any] | None:
	"""A one-message call to the model, or one input to embed: None when it answers, else why it
	didn't."""
	from frappe.flow.lib.model import SITE_PROVIDER, litellm_route

	provider, _sep, model = model_id.partition("/")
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
	return None


def check_grove(route: str, api_key: str | None, base_url: str, embedding: bool) -> dict[str, Any] | None:
	"""The same check as a plain request to Grove's gateway."""
	from frappe.flow.lib.model import SITE_PROVIDER

	api, _sep, model = route.partition("/")
	label = _label(SITE_PROVIDER)
	headers = {"Authorization": f"Bearer {api_key}"}
	body: dict[str, Any] = {"model": model, "messages": [{"role": "user", "content": "ping"}]}
	if embedding:
		url, body = f"{base_url}/embeddings", {"model": model, "input": ["ping"]}
	elif api == "anthropic":
		url, body["max_tokens"] = f"{base_url}/v1/messages", 16
		headers = {"x-api-key": api_key or "", "anthropic-version": "2023-06-01"}
	else:
		url, body["max_completion_tokens"] = f"{base_url}/chat/completions", 16
	try:
		response = requests.post(url, headers=headers, json=body, timeout=20)
	except requests.RequestException:
		return _refused("unreachable", _("Couldn't reach {0} from this server.").format(label))
	if response.ok:
		return None
	if response.status_code == 401:
		return _refused("wrong_key", _("{0} didn't accept this key.").format(label))
	if response.status_code in (502, 503, 504):
		return _refused("unreachable", _("Couldn't reach {0} from this server.").format(label))
	if response.status_code in (403, 404):
		return _refused("not_offered", _("{0} doesn't offer this model to your key.").format(label))
	error = Exception(response.text or f"Error code: {response.status_code}")
	return _refusal_in(error, SITE_PROVIDER, model)


def _refusal_in(e: Exception, provider: str, model: str) -> dict[str, Any] | None:
	"""Why a call failed, read from the service's own words; None when it did answer."""
	text = str(e).lower()
	if any(sign in text for sign in NO_CREDIT):
		return _refused("no_credit", _("This {0} account is out of credit.").format(_label(provider)))
	if "max_tokens" in text or "max tokens" in text:
		return None  # it answered, only longer than the check allows
	if any(sign in text for sign in NO_MODEL):
		return _refused("not_offered", _("{0} has no model called {1}.").format(_label(provider), model))
	return _refused("failed", service_message(e))


def service_message(e: Exception) -> str:
	"""A service's own message, not LiteLLM's wrapping of it: the `message` of its JSON or dict,
	else the text without its exception names."""
	text = str(e)
	for found in re.finditer(r"""["']message["']\s*:\s*(["'])((?:\\.|(?!\1).)*)\1""", text):
		if found.group(2):
			return re.sub(r"""\\(["'])""", r"\1", found.group(2))[:300]
	return re.sub(r"^litellm\.\w+:\s*(\w+\s+-\s+)?", "", text)[:300] or type(e).__name__


def _save_provider(provider: str, api_key: str | None, base_url: str | None) -> None:
	doc = (
		frappe.get_doc("Flow Provider", provider)
		if frappe.db.exists("Flow Provider", provider)
		else frappe.new_doc("Flow Provider", provider=provider)
	)
	doc.update({"enabled": 1, "api_key": api_key, "base_url": base_url})
	doc.save()


def _save_model(provider: str, model: str, embedding: bool = False) -> str:
	"""The Flow Model for `model`, saved once: a second connection keeps the first one's."""
	model_id = f"{provider}/{model}"
	if name := frappe.db.get_value("Flow Model", {"model_id": model_id}):
		frappe.has_permission("Flow Model", "write", doc=name, throw=True)
		frappe.get_doc("Flow Model", name).db_set({"enabled": 1, "embedding": embedding})
		return name
	title = _title(model)
	if frappe.db.exists("Flow Model", title):
		title = f"{title} ({_label(provider)})"
	doc = frappe.new_doc(
		"Flow Model", title=title, provider=provider, model_id=model, enabled=1, embedding=embedding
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
