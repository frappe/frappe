import frappe
from frappe.database.schema import add_column


def execute():
	"""Clients created before `is_dynamic_client` was added send the secret in the request body."""
	if frappe.db.has_column("OAuth Client", "is_dynamic_client"):
		return

	add_column("OAuth Client", "token_endpoint_auth_method", "Select")

	client = frappe.qb.DocType("OAuth Client")
	(
		frappe.qb.update(client)
		.set(client.token_endpoint_auth_method, "Client Secret Post")
		.where(client.token_endpoint_auth_method.isnull() | (client.token_endpoint_auth_method != "None"))
	).run()
