import frappe


def execute():
	singles = frappe.qb.DocType("Singles")
	role = (
		frappe.qb.from_(singles)
		.select(singles.value)
		.where((singles.doctype == "Portal Settings") & (singles.field == "default_role"))
		.run(pluck=True)
	)
	if role and role[0] and frappe.db.exists("Role", role[0]):
		frappe.db.set_single_value("Website Settings", "default_signup_role", role[0])
