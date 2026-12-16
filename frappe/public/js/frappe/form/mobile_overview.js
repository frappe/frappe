// Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and Contributors
// MIT License. See license.txt

/**
 * Above a saved form's tabs on a phone: the title, with the page's status
 * badge beside it. The page head shows the ID there instead of the title, or
 * the doctype when the title is all there is (see frappe.ui.form.get_breadcrumbs).
 */
frappe.ui.form.MobileOverview = class MobileOverview {
	constructor(frm, parent) {
		this.frm = frm;
		this.$wrapper = $('<div class="form-mobile-overview hidden-lg"></div>').prependTo(parent);
		this.$indicator_home = frm.page.indicator.parent();
	}

	static title(frm) {
		return strip_html(__(frappe.model.get_doc_title(frm.doc)));
	}

	static shows_title(frm) {
		return frappe.is_mobile() && !frm.is_new() && !frm.meta.issingle;
	}

	static page_title(frm) {
		const has_own_id =
			frm.meta.title_field &&
			frm.meta.autoname !== "hash" &&
			MobileOverview.title(frm) !== frm.docname;
		return has_own_id ? frm.docname : __(frm.doctype);
	}

	refresh() {
		const frm = this.frm;
		frm.page.indicator.appendTo(this.$indicator_home);
		this.$wrapper.empty();
		if (!MobileOverview.shows_title(frm)) return;

		$('<div class="form-mobile-overview__head"></div>')
			.append(
				$('<h2 class="form-mobile-overview__title"></h2>').text(MobileOverview.title(frm)),
				frm.page.indicator
			)
			.appendTo(this.$wrapper);
	}
};
