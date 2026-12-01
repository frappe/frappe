import frappe
from frappe.utils.password import delete_all_passwords_for


def execute():
	delete_all_passwords_for("Studio Settings", "Studio Settings")
	frappe.db.delete("Singles", {"doctype": "Studio Settings"})
