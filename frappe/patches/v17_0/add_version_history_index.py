from frappe.core.doctype.version.version import on_doctype_update


def execute():
	on_doctype_update()
