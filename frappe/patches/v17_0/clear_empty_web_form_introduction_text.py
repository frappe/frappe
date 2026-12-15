import frappe
from frappe.website.doctype.web_form.web_form import is_empty_html


def execute():
	last_name = ""
	while web_forms := frappe.get_all(
		"Web Form",
		filters={"introduction_text": ("is", "set"), "name": (">", last_name)},
		fields=["name", "introduction_text"],
		order_by="name asc",
		page_length=100,
	):
		last_name = web_forms[-1].name
		if names := [web_form.name for web_form in web_forms if is_empty_html(web_form.introduction_text)]:
			frappe.db.set_value(
				"Web Form", {"name": ("in", names)}, "introduction_text", "", update_modified=False
			)
