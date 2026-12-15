# Copyright (c) 2026, Frappe Technologies and contributors
# License: MIT. See LICENSE

import re
from typing import Any
from urllib.parse import urlparse

import requests

import frappe
from frappe import _
from frappe.flow.lib.model import clear_enabled_cache
from frappe.model.document import Document
from frappe.model.naming import validate_name

MODEL_ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_\-]*\/~?[A-Za-z0-9][A-Za-z0-9_\-:.\/]*$")


class FlowModel(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.core.doctype.has_role.has_role import HasRole
		from frappe.types import DF

		api_key: DF.Password | None
		base_url: DF.Data | None
		context_window: DF.Int
		embedding: DF.Check
		enabled: DF.Check
		extra_params: DF.JSON | None
		model_id: DF.Data
		provider: DF.Link | None
		roles: DF.TableMultiSelect[HasRole]
		title: DF.Data
	# end: auto-generated types

	def validate(self):
		self._normalize()
		self._apply_provider()
		self._validate_model_id()
		self._validate_base_url()
		self._validate_extra_params()
		self._validate_provider_known()
		self._resolve_context_window()

	def after_insert(self):
		# the Assistant chats: an embedding model is no model for it
		if not self.enabled or self.embedding:
			return
		from frappe.flow.assistant import ensure_builtin_assistant

		ensure_builtin_assistant(model=self.name)

	def on_change(self):
		clear_enabled_cache()

	def on_trash(self):
		clear_enabled_cache()

	def before_rename(self, old: str, new: str, merge: bool = False) -> None:
		# move the setting here, so Frappe's update doesn't treat the rename as a new model
		if not merge and frappe.get_cached_doc("Flow Knowledge Settings").embedding_model == old:
			frappe.db.set_single_value(
				"Flow Knowledge Settings", "embedding_model", validate_name(self.doctype, new)
			)

	def _normalize(self):
		for field in ("title", "model_id", "base_url"):
			value = self.get(field)
			if isinstance(value, str):
				self.set(field, value.strip())
		if isinstance(self.api_key, str):
			self.api_key = self.api_key.strip()

	def _apply_provider(self):
		# A linked provider lets the user enter just the model; compose the
		# canonical provider/model id. Idempotent if the prefix is already present.
		if not self.provider:
			return
		prefix = f"{self.provider}/"
		if self.model_id and not self.model_id.startswith(prefix):
			self.model_id = prefix + self.model_id

	def _validate_model_id(self):
		if not MODEL_ID_PATTERN.match(self.model_id or ""):
			frappe.throw(
				_(
					"Model ID must be in <code>provider/model</code> form (e.g. <code>anthropic/claude-sonnet-4-6</code>). Only lowercase provider names and alphanumerics, dashes, dots, colons or slashes in the model part are allowed. The model part may start with ~."
				),
				title=_("Invalid Model ID"),
			)

	def _validate_base_url(self):
		if not self.base_url:
			return
		parsed = urlparse(self.base_url)
		if parsed.scheme not in ("http", "https") or not parsed.netloc:
			frappe.throw(
				_("Base URL must be an absolute http(s) URL."),
				title=_("Invalid Base URL"),
			)

	def _validate_extra_params(self):
		self.extra_params = self.extra_params or None  # a JSON column rejects ""
		try:
			params = self.model_params()
		except ValueError:
			frappe.throw(_("Extra Params must be valid JSON."), title=_("Invalid Extra Params"))
		if not isinstance(params, dict):
			frappe.throw(_("Extra Params must be a JSON object."), title=_("Invalid Extra Params"))

	def model_params(self) -> dict[str, Any]:
		"""Extra Params as a dict, sent with every call to this model."""
		return frappe.parse_json(self.extra_params) if self.extra_params else {}

	def _resolve_context_window(self):
		# Always derived from the model — never user input. Keeps the last detected value when
		# litellm can't resolve the model, and 0 otherwise (callers fall back to a default).
		self.context_window = _detect_context_window(self.model_id) or self.context_window or 0

	def _validate_provider_known(self):
		from frappe.flow.lib.model import SITE_PROVIDER

		if self.provider == SITE_PROVIDER:
			return  # not LiteLLM's: the flow server routes it, and Grove knows its models
		try:
			import litellm
		except ImportError:
			return
		try:
			litellm.get_llm_provider(self.model_id)
		except Exception as e:
			frappe.throw(str(e)[:500], title=_("Invalid Model ID"))

	@frappe.whitelist(methods=["GET", "POST"])
	def test_connection(self):
		self.check_permission("write")

		from frappe.flow.lib.model import SITE_PROVIDER, litellm_route, resolve_provider_credentials

		provider_creds = resolve_provider_credentials(self.model_id, self.provider)
		api_key = self.get_password("api_key", raise_exception=False) or provider_creds.get("api_key") or None
		model, base_url = litellm_route(self.model_id, self.base_url or provider_creds.get("base_url"))
		if self.provider == SITE_PROVIDER:  # a Grove site never loads LiteLLM
			from frappe.flow.api.setup import check_grove

			if refused := check_grove(model, api_key, base_url, embedding=False):
				frappe.throw(refused["message"], title=_("Connection Failed"))
			return {"ok": True, "message": _("Connection OK")}

		try:
			import litellm
		except ImportError:
			frappe.throw(
				_("LiteLLM is not installed. Run <code>bench setup requirements</code>."),
				title=_("Missing Dependency"),
			)

		kwargs = {
			**self.model_params(),
			"model": model,
			"api_key": api_key,
			"messages": [{"role": "user", "content": "ping"}],
			"max_tokens": 1,
			"timeout": 15,
		}
		if base_url:
			kwargs["api_base"] = base_url

		try:
			litellm.completion(**kwargs)
		except Exception as e:
			frappe.throw(str(e)[:500] or type(e).__name__, title=_(type(e).__name__))

		return {"ok": True, "message": _("Connection OK")}


def _detect_context_window(model_id: str) -> int:
	"""Max input tokens for `model_id` per litellm, else for the id behind its prefix
	(a gateway's custom_openai/openai/gpt-x), or 0 if neither is mapped."""
	from frappe.flow.lib.model import SITE_PROVIDER

	if model_id.startswith(f"{SITE_PROVIDER}/"):
		from flow_harness.model.catalog import model_limits

		return model_limits(model_id)[0] or 0  # a Grove site never loads LiteLLM

	import litellm

	for candidate in (model_id, model_id.partition("/")[2]):
		try:
			window = litellm.get_model_info(candidate).get("max_input_tokens")
		except Exception:
			continue
		if window:
			return int(window)
	return 0


@frappe.whitelist(methods=["GET", "POST"])
def get_provider_models(provider: str | None = None) -> list[str]:
	"""A provider's model IDs as they are saved: asked live, else from LiteLLM's catalog."""
	from frappe.flow.lib.model import SITE_PROVIDER

	if not provider or not frappe.has_permission("Flow Model", "write"):
		return []
	provider = provider.strip().lower()
	if provider == SITE_PROVIDER:
		return _grove_models()  # a Grove site never loads LiteLLM
	prefix = f"{provider}/"
	try:
		# litellm strips one prefix, so always add ours
		return sorted({prefix + model for model in _live_models(provider)})
	except Exception:
		import litellm

		# the catalog's ids may carry the prefix already
		catalog = litellm.models_by_provider.get(provider, set())
		return sorted({model if model.startswith(prefix) else prefix + model for model in catalog})


def _grove_models() -> list[str]:
	"""The models the site key may use, from the gateway's OpenAI and Anthropic lists."""
	from flow_harness.model.providers.grove import is_claude

	from frappe.flow.lib.model import SITE_PROVIDER, site_key

	key = site_key()
	if not key:
		return []
	gateway = key["gateway_url"].rstrip("/")
	headers = {"Authorization": f"Bearer {key['api_key']}"}
	models = set()
	for path, claude in (("openai/v1/models", False), ("anthropic/v1/models", True)):
		try:
			response = requests.get(f"{gateway}/{path}", headers=headers, timeout=10)
			response.raise_for_status()
			# Flow sends Claude to the Anthropic API and the rest to OpenAI's: each list gives those alone
			rows = response.json()["data"]
			models.update(f"{SITE_PROVIDER}/{row['id']}" for row in rows if is_claude(row["id"]) == claude)
		except (requests.RequestException, ValueError, KeyError, TypeError):
			frappe.logger("flow").warning(f"Grove did not list its models at /{path}", exc_info=True)
	return sorted(models)


def _live_models(provider: str) -> list[str]:
	"""The provider's /models list for its key and Base URL, like the harness's model picker."""
	from flow_harness.model.discovery import MODEL_ENDPOINTS

	doc = frappe.get_doc("Flow Provider", provider)
	api_key = doc.get_password("api_key", raise_exception=False) or ""
	base = (doc.base_url or "").rstrip("/")
	if provider == "ollama_chat":
		url = f"{base}/v1/models"  # its OpenAI-style list
	else:
		url = (base if base.endswith("/models") else f"{base}/models") if base else MODEL_ENDPOINTS[provider]
	params = {}
	if provider == "anthropic":
		headers = {"x-api-key": api_key, "anthropic-version": "2023-06-01"}
		params = {"limit": 1000}
	elif provider == "gemini":
		headers = {"x-goog-api-key": api_key}
		params = {"pageSize": 1000}
	else:
		headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
	if provider == "openrouter":
		params = {"output_modalities": "text,embeddings"}  # its list is chat models alone by default
	response = requests.get(url, headers=headers, params=params, timeout=10)
	response.raise_for_status()
	data = response.json()
	ids = (row.get("id") or row.get("name") for row in data.get("data", data.get("models")))
	return [str(model_id).removeprefix("models/") for model_id in ids if model_id]
