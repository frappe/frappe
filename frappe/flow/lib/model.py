# Copyright (c) 2026, Frappe Technologies and contributors
# License: MIT. See LICENSE

"""Model credentials for the flow server."""

from __future__ import annotations

import asyncio
from typing import Any

import frappe
from frappe import _
from frappe.utils import sbool

# Grove, Frappe Cloud's AI gateway, keyed by site config: the provider of its models
SITE_PROVIDER = "grove"
ENABLED_CACHE_KEY = "flow_enabled"
# the longest a model check waits for its answer, retries included
CHECK_TIMEOUT = 30


def agent_model(agent: str) -> str | None:
	"""The Flow Model `agent` runs on: its own, else the site's default. None when there is neither."""
	return frappe.get_cached_value("Flow Agent", agent, "model") or frappe.get_single_value(
		"Flow Settings", "default_model"
	)


def is_enabled() -> bool:
	"""Whether Flow can chat on this site: an enabled agent runs on a chat model that can answer.
	The same for every user; callers check the user's access to Flow themselves."""
	if is_turned_off():
		return False
	return frappe.cache.get_value(ENABLED_CACHE_KEY, generator=_enabled_state)["ready"]


def is_turned_off() -> bool:
	"""Whether `disable_flow` is set in the site's config, or in the bench's, which a site can't undo."""
	bench = frappe.get_common_site_config(cached=True)
	return bool(sbool(bench.get("disable_flow")) or sbool(frappe.conf.disable_flow))


def throw_if_turned_off() -> None:
	if is_turned_off():
		frappe.throw(_("Flow is turned off."), frappe.PermissionError, title=_("Flow"))


def _enabled_state() -> dict[str, bool]:
	usable = usable_chat_models()
	agents = frappe.get_all("Flow Agent", filters={"enabled": 1}, pluck="name") if usable else []
	return {"ready": any(agent_model(agent) in usable for agent in agents)}


def default_model_needed() -> bool:
	"""Whether an enabled agent waits for the admin to choose the default model, or to turn it on."""
	if not frappe.db.exists("Flow Agent", {"enabled": 1, "model": ("is", "not set")}):
		return False
	default = frappe.get_single_value("Flow Settings", "default_model")
	usable = usable_chat_models()
	# with no model at all, the first one added becomes the default
	return default not in usable if default else bool(usable)


def usable_chat_models() -> list[str]:
	"""The enabled chat models with a key or an address of their own, or whose provider is
	enabled, oldest first."""
	providers = set(frappe.get_all("Flow Provider", filters={"enabled": 1}, pluck="name"))
	models = frappe.get_all(
		"Flow Model",
		filters={"enabled": 1, "embedding": 0},
		fields=["name", "provider", "model_id", "api_key", "base_url"],
		order_by="creation asc",
	)
	return [
		model.name
		for model in models
		if (model.api_key or model.base_url or _model_provider(model) in providers)
		# not one whose provider Flow dropped
		and is_provider_supported(_model_provider(model))
	]


def _model_provider(model) -> str:
	return model.provider or model.model_id.partition("/")[0]


def clear_enabled_cache() -> None:
	"""Clears now and again once the transaction ends, so a read in between can't keep the old answer."""
	_delete_enabled_cache()
	frappe.db.after_commit.add(_delete_enabled_cache)
	frappe.db.after_rollback.add(_delete_enabled_cache)


def _delete_enabled_cache() -> None:
	frappe.cache.delete_value(ENABLED_CACHE_KEY)


def model_config(model: str, *, check_permission: bool = True) -> dict[str, Any]:
	"""The daemon's model, api_key, api_base, api and model_params for a Flow Model the user may use."""
	if check_permission and not frappe.has_permission("Flow Model", "read", model):
		frappe.throw(
			_("You don't have permission to use {0}. Use a different model instead.").format(model),
			frappe.PermissionError,
			title=_("Model Not Permitted"),
		)
	doc = frappe.get_doc("Flow Model", model)
	if not doc.enabled:
		frappe.throw(_("Flow Model {0} is disabled.").format(model), title=_("Disabled Model"))
	provider = resolve_provider_credentials(doc.model_id, doc.provider)
	config = {
		"model": doc.model_id,
		"api_key": doc.get_password("api_key", raise_exception=False) or provider.get("api_key"),
		"api_base": doc.base_url or provider.get("base_url"),
	}
	if api := custom_provider_api(_model_provider(doc)):
		config["api"] = api
	if model_params := doc.model_params():
		config["model_params"] = model_params
	return config


def resolve_provider_credentials(model_id: str, provider: str | None = None) -> dict[str, Any]:
	"""Look up central Flow Provider credentials for a model's provider. A Grove model's come
	from site config."""
	if provider == SITE_PROVIDER:
		if not frappe.db.get_value("Flow Provider", SITE_PROVIDER, "enabled"):
			frappe.throw(
				_("Grove is turned off. Turn it on, or pick another model, in Settings → Models."),
				title=_("Grove Turned Off"),
			)
		return site_credentials()
	provider = provider or model_id.partition("/")[0]
	if not provider or not frappe.db.exists("Flow Provider", provider):
		return {}

	doc = frappe.get_doc("Flow Provider", provider)
	if not doc.enabled:
		return {}

	return {
		"api_key": doc.get_password("api_key", raise_exception=False) or None,
		"base_url": doc.base_url or None,
	}


def ping_model(
	model_id: str,
	api_key: str | None,
	base_url: str | None,
	*,
	params: dict[str, Any] | None = None,
	embedding: bool = False,
) -> None:
	"""One message to the model, or one input to embed, sent as the flow server sends it. Raises
	the harness's ProviderError when the service refuses, ValueError for a model it can't call
	and TimeoutError when no answer comes."""
	from flow_harness.model import ProviderError, get_model
	from flow_harness.model.embeddings import embed

	provider = model_id.partition("/")[0]
	if not is_provider_supported(provider):
		raise ValueError(_("Flow doesn't know the provider {0}.").format(provider))
	api = custom_provider_api(provider)
	if embedding:
		# one short try, as a check of a chat model is over in CHECK_TIMEOUT: the model's own
		# timeout is for indexing
		embed(
			model_id,
			["ping"],
			api=api,
			api_key=api_key,
			api_base=base_url,
			params={**(params or {}), "timeout": 20},
			retries=0,
		)
		return
	model = get_model(model_id, api=api, api_key=api_key, api_base=base_url, params=params)
	retried_fault_kinds = []
	try:
		asyncio.run(asyncio.wait_for(_send_ping(model, retried_fault_kinds), CHECK_TIMEOUT))
	except TimeoutError:
		if not retried_fault_kinds:
			raise
		# the service answered, but asked to wait longer than a check does
		raise ProviderError(
			kind=retried_fault_kinds[-1],
			retryable=True,
			status_code=None,
			provider=provider,
			detail=_("The service is busy: it asked to try again later."),
		) from None


async def _send_ping(model, retried_fault_kinds: list) -> None:
	from flow_harness.events import Retry, UserMessage
	from flow_harness.model import ModelRequest

	request = ModelRequest(messages=[UserMessage(content="ping")], max_output_tokens=16)
	async for event in model.run(request):
		if isinstance(event, Retry) and event.status == "scheduled":
			retried_fault_kinds.append(event.kind)


def is_model_supported(model: str) -> bool:
	"""Whether the flow server can call Flow Model `model`'s provider."""
	row = frappe.db.get_value("Flow Model", model, ["provider", "model_id"], as_dict=True)
	return bool(row) and is_provider_supported(_model_provider(row))


def is_provider_supported(provider: str) -> bool:
	"""Whether the flow server can call `provider`: one it has a client for, or one of the site's
	own with its API."""
	return provider in builtin_providers() or bool(custom_provider_api(provider))


def builtin_providers() -> set[str]:
	"""The providers Flow calls with a key and an address: not Codex, which signs in, nor the mock."""
	from flow_harness.model import registered_providers

	return registered_providers() - {"codex", "mock"}


def custom_provider_api(provider: str | None) -> str | None:
	"""The API of a provider of one's own; None for one Flow knows."""
	if not provider:
		return None
	return frappe.db.get_value("Flow Provider", provider, "api") or None


def site_key() -> dict[str, str] | None:
	"""The first `ai_keys` entry Frappe Cloud writes into site config: {gateway_url, api_key}.
	Site config is cached for up to a minute, so a key not in it yet is read from the file."""
	return _first_key(frappe.conf) or _first_key(frappe.get_site_config())


def _first_key(conf: dict) -> dict[str, str] | None:
	entry = (conf.get("ai_keys") or [None])[0]
	if isinstance(entry, dict) and entry.get("gateway_url") and entry.get("api_key"):
		return entry
	return None


def site_credentials() -> dict[str, Any]:
	"""The site key and its gateway; the flow server picks the gateway's API for each model."""
	key = site_key()
	if not key:
		frappe.throw(
			_("This site no longer has a Grove key. Connect another provider in Settings → Models."),
			title=_("No Grove Key"),
		)
	return {"api_key": key["api_key"], "base_url": key["gateway_url"]}
