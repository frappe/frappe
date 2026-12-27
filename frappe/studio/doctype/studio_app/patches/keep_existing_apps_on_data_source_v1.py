import frappe


def execute():
	"""New apps start on data source version v2. Apps that exist now have page scripts written for v1."""
	StudioApp = frappe.qb.DocType("Studio App")
	frappe.qb.update(StudioApp).set(StudioApp.data_source_version, "v1").run()
