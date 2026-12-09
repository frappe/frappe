import frappe


@frappe.whitelist(methods=["GET", "POST"])
def get_print_styles():
	return frappe.get_all("Print Style", filters={"disabled": 0}, pluck="name", order_by="creation asc")


@frappe.whitelist(methods=["GET", "POST"])
def get_print_settings_to_show(doctype: str, docname: str):
	doc = frappe.read_doc(doctype, docname)
	print_settings = frappe.get_single("Print Settings")

	if hasattr(doc, "get_print_settings"):
		fields = doc.get_print_settings() or []
	else:
		return []

	print_settings_fields = []
	for fieldname in fields:
		df = print_settings.meta.get_field(fieldname)
		if not df:
			continue
		df.default = print_settings.get(fieldname)
		print_settings_fields.append(df)

	return print_settings_fields
