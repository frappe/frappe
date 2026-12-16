# Copyright (c) 2026, Frappe Technologies and contributors
# License: MIT. See LICENSE

import frappe
from frappe import _
from frappe.model.document import Document


class FlowSettings(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		default_model: DF.Link | None
		guest_messages_per_hour: DF.Int
		search_api_key: DF.Password | None
		search_provider: DF.Literal["DuckDuckGo", "Brave", "Tavily", "Exa"]
		small_model: DF.Link | None
	# end: auto-generated types

	def validate(self):
		if (self.search_provider or "DuckDuckGo") != "DuckDuckGo" and not self.search_api_key:
			frappe.throw(
				_("{0} needs a Search API Key.").format(self.search_provider), title=_("Missing API Key")
			)
		self._validate_default_model()

	def on_change(self):
		from frappe.flow.lib.model import clear_enabled_cache

		clear_enabled_cache()

	def _validate_default_model(self):
		if not (self.default_model and self.has_value_changed("default_model")):
			return
		if frappe.db.get_value("Flow Model", self.default_model, "embedding"):
			frappe.throw(
				_("{0} is an embedding model. Choose one that chats.").format(self.default_model),
				title=_("Invalid Default Model"),
			)


def fill_default_model(model: str) -> None:
	"""Make `model` the site's default unless it has one."""
	current = frappe.db.get_single_value("Flow Settings", "default_model")
	if current and frappe.db.exists("Flow Model", current):
		return
	# not a save, which fails while the web search lacks its key
	frappe.db.set_single_value("Flow Settings", "default_model", model)


def unset_chat_model(model: str) -> None:
	"""Empty the settings that `model`, now an embedding model, was chosen for. The next chat model
	added becomes the default."""
	for field in ("default_model", "small_model"):
		if frappe.db.get_single_value("Flow Settings", field) == model:
			frappe.db.set_single_value("Flow Settings", field, None)


def replace_unusable_default_model(model: str) -> None:
	"""Make `model`, the first run's pick, the default when agents wait for one that answers."""
	from frappe.flow.lib.model import default_model_needed

	if default_model_needed():
		frappe.db.set_single_value("Flow Settings", "default_model", model)
