// Copyright (c) 2019, Frappe Technologies and contributors
// For license information, please see license.txt

frappe.ui.form.on("Dashboard", {
	refresh: function (frm) {
		frm.add_custom_button(__("Show Dashboard"), () =>
			frappe.set_route("dashboard-view", frm.doc.name)
		);

		if (!frappe.boot.developer_mode && frm.doc.is_standard) {
			frm.disable_form();
			let intro = __("Standard dashboards can only be edited in developer mode.");
			if (frappe.model.can_create(frm.doctype)) {
				intro += " " + __("To make changes, use {0} from the menu.", [__("Duplicate")]);
			}
			frm.set_intro(intro);
		}

		frm.set_query("chart", "charts", function () {
			return {
				filters: {
					is_public: 1,
				},
			};
		});

		frm.set_query("card", "cards", function () {
			return {
				filters: {
					is_public: 1,
				},
			};
		});
	},
});
