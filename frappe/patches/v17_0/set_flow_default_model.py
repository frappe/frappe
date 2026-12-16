import frappe


def execute():
	"""The Assistant's model becomes the site's default, which the Assistant then follows."""
	from frappe.flow.assistant.assistant import ASSISTANT_AGENT_NAME
	from frappe.flow.lib.model import usable_chat_models

	if frappe.db.get_single_value("Flow Settings", "default_model"):
		return
	own = frappe.db.get_value("Flow Agent", ASSISTANT_AGENT_NAME, "model")
	usable = usable_chat_models()
	candidates = usable or frappe.get_all(
		"Flow Model", filters={"enabled": 1, "embedding": 0}, pluck="name", order_by="creation asc"
	)
	default = own if own in candidates else next(iter(candidates), None)
	if default:
		frappe.db.set_single_value("Flow Settings", "default_model", default)
	# a model that can't chat goes too, or the Assistant would never follow the default
	if own and (own == default or own not in usable):
		frappe.db.set_value("Flow Agent", ASSISTANT_AGENT_NAME, "model", None, update_modified=False)
