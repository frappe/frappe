import frappe


def execute():
	"""Flow no longer loads extensions, so the tools they added go, and agents stop listing them."""
	tools = frappe.get_all("Flow Tool", {"type": "Server"}, pluck="name")
	if not tools:
		return
	frappe.db.delete("Flow Agent Tool", {"tool": ("in", tools)})
	for tool in tools:
		frappe.delete_doc("Flow Tool", tool, ignore_permissions=True, force=True)
