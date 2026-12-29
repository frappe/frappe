# Copyright (c) 2026, Frappe Technologies and contributors
# License: MIT. See LICENSE

import re
from urllib.parse import urlparse

import frappe
from frappe import _
from frappe.flow.lib.model import clear_enabled_cache
from frappe.model.document import Document

# a provider of one's own names its models <name>/<model>
CUSTOM_NAME = re.compile(r"^[a-z0-9][a-z0-9_-]*$")


class FlowProvider(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		api: DF.Literal["", "chat_completions", "anthropic_messages", "responses", "gemini"]
		api_key: DF.Password | None
		base_url: DF.Data | None
		enabled: DF.Check
		provider: DF.Autocomplete
	# end: auto-generated types

	def autoname(self):
		# Normalize before naming so the docname is the lowercase prefix of its models' IDs.
		self.provider = (self.provider or "").strip().lower()
		self.name = self.provider

	def validate(self):
		self._normalize()
		if self.is_new() or self.has_value_changed("api") or self.has_value_changed("base_url"):
			if self.api:
				self._validate_custom()
			else:
				self._validate_provider_known()
			self._validate_azure()
		self._validate_base_url()

	def on_change(self):
		clear_enabled_cache()

	def on_trash(self):
		clear_enabled_cache()

	def _normalize(self):
		self.provider = (self.provider or "").strip().lower()
		if isinstance(self.base_url, str):
			self.base_url = self.base_url.strip()
		if isinstance(self.api_key, str):
			self.api_key = self.api_key.strip()

	def _validate_provider_known(self):
		from frappe.flow.lib.model import builtin_providers

		# not is_provider_supported, which reads the API saved before this change
		if self.provider not in builtin_providers():
			frappe.throw(
				_("Flow doesn't know the provider {0}. For a server of your own, set its API.").format(
					frappe.bold(self.provider)
				),
				title=_("Invalid Provider"),
			)

	def _validate_custom(self):
		"""A provider of one's own: a name Flow doesn't know already, at its own address."""
		from flow_harness.model import registered_providers

		if not CUSTOM_NAME.match(self.provider):
			frappe.throw(
				_("A provider's name may have only lowercase letters, digits, dashes and underscores."),
				title=_("Invalid Provider"),
			)
		if self.provider in registered_providers():
			frappe.throw(
				_("Flow knows {0} already. Leave its API empty, or give your server another name.").format(
					frappe.bold(self.provider)
				),
				title=_("Invalid Provider"),
			)
		if not self.base_url:
			frappe.throw(_("Set the Base URL of your server."), title=_("Missing Base URL"))

	def _validate_azure(self):
		"""Azure has no address but the resource's own."""
		if self.provider == "azure" and not self.base_url:
			frappe.throw(
				_("Set the Base URL to your Azure resource's endpoint."), title=_("Missing Base URL")
			)

	def _validate_base_url(self):
		if not self.base_url:
			return
		parsed = urlparse(self.base_url)
		if parsed.scheme not in ("http", "https") or not parsed.netloc:
			frappe.throw(_("Base URL must be an absolute http(s) URL."), title=_("Invalid Base URL"))
