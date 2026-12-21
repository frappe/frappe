import frappe


def execute():
	# events queued before this version name the site, its team and its users
	frappe.cache.delete_keys("pulse-client:")
