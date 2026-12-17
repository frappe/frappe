frappe.provide("frappe.query_reports");

frappe.views.load_reports = async () => {
	if (!frappe.DataTable) await frappe.require_datatable();
	return frappe.require("report.bundle.js");
};

frappe.standard_pages["query-report"] = () =>
	frappe.views.load_reports().then(() => frappe.standard_pages["query-report"]());
