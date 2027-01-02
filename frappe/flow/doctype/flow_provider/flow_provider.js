// Copyright (c) 2026, Frappe Technologies and contributors
// License: MIT. See LICENSE

frappe.ui.form.on("Flow Provider", {
	refresh(frm) {
		// the list only suggests: a server of one's own takes a name of its own
		frm.fields_dict.provider.df.ignore_validation = true;
	},
});
