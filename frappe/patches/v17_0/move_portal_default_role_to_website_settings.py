import frappe
from frappe.website.doctype.website_settings.website_settings import add_signup_role


def execute():
	singles = frappe.qb.DocType("Singles")
	role = (
		frappe.qb.from_(singles)
		.select(singles.value)
		.where((singles.doctype == "Portal Settings") & (singles.field == "default_role"))
		.run(pluck=True)
	)
	if role and role[0] and frappe.db.exists("Role", role[0]):
		add_signup_role(role[0])
