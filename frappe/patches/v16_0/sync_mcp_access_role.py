import frappe
from frappe.core.doctype.system_settings.system_settings import clear_system_settings_cache


def execute():
	"""Create the MCP Access Role table before anything loads System Settings.

	Every `now()` call loads System Settings with its child tables. Model sync can add
	`additional_mcp_roles` before it creates this table, and a failed migrate leaves the
	site in that state. Drop the half-synced field, create the table, then sync it back.
	"""
	if frappe.db.table_exists("MCP Access Role", cached=False):
		return

	frappe.db.delete("DocField", {"parent": "System Settings", "fieldname": "additional_mcp_roles"})
	frappe.clear_cache(doctype="System Settings")
	clear_system_settings_cache()

	frappe.reload_doc("core", "doctype", "mcp_access_role")
	frappe.reload_doc("core", "doctype", "system_settings", force=True)
