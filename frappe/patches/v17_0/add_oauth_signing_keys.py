import frappe


def execute():
	frappe.db.create_signing_key_table()
	# Apps already registered check ID tokens with their client secret until an admin switches them.
	frappe.db.set_value("OAuth Client", {}, "id_token_signing_algorithm", "HS256", update_modified=False)
