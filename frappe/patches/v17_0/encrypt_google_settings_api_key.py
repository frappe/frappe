# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and Contributors
# License: MIT. See LICENSE

import frappe
from frappe.utils.password import set_encrypted_password


def execute():
	"""Move the API key of Google Settings from the Singles table into __Auth."""
	api_key = frappe.db.get_single_value("Google Settings", "api_key")
	if not api_key or set(api_key) == {"*"}:
		return

	set_encrypted_password("Google Settings", "Google Settings", api_key, "api_key")
	frappe.db.set_single_value("Google Settings", "api_key", "*" * len(api_key), update_modified=False)
