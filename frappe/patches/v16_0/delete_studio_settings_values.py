import frappe


def execute():
	frappe.db.delete("Singles", {"doctype": "Studio Settings"})
