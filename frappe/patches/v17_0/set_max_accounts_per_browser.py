import frappe


def execute():
	if frappe.db.get_single_value("System Settings", "allow_multiple_accounts"):
		return
	if not frappe.db.get_single_value("System Settings", "max_accounts_per_browser"):
		frappe.db.set_single_value("System Settings", "max_accounts_per_browser", 5)
