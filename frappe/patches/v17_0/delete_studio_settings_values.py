import frappe


def execute():
	frappe.db.delete("__Auth", {"doctype": "Studio Settings"})
	frappe.db.delete("Singles", {"doctype": "Studio Settings"})
