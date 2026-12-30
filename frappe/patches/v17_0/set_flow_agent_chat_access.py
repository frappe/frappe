import frappe


def execute():
	"""The Public checkbox became the Guests option of Chat Access."""
	# the removed field's column stays, except on sites that never had it
	if frappe.db.has_column("Flow Agent", "public"):
		frappe.db.set_value("Flow Agent", {"public": 1}, "chat_access", "Guests", update_modified=False)
