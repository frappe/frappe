frappe.provide("frappe.query_reports");

frappe.views.load_reports = () => frappe.require("report.bundle.js");

frappe.standard_pages["query-report"] = () =>
	frappe.views.load_reports().then(() => frappe.standard_pages["query-report"]());
