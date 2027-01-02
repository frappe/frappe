from frappe.integrations.doctype.integration_request.integration_request import on_doctype_update


def execute():
	on_doctype_update()
