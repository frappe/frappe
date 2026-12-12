import frappe
from frappe.website.doctype.web_form.web_form import is_empty_html


def execute():
	web_forms = frappe.get_all(
		"Web Form",
		filters={"introduction_text": ("is", "set")},
		fields=["name", "introduction_text"],
	)
	if names := [web_form.name for web_form in web_forms if is_empty_html(web_form.introduction_text)]:
		frappe.db.set_value(
			"Web Form", {"name": ("in", names)}, "introduction_text", "", update_modified=False
		)
