// Copyright (c) 2019, Frappe Technologies and contributors
// For license information, please see license.txt

frappe.ui.form.on("Tag", {
	after_save() {
		// Desk caches tag colours per page; fetch them again on the next render
		frappe.tags.reset_colors();
	},
});
