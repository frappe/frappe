// Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and Contributors
// MIT License. See license.txt

const FACTS_SHOWN = 2;

// whole words only: "INR" is in "Cash - INR", not in "Reinrich"
const in_words = (text, part) => {
	const words = (value) =>
		` ${value
			.toLowerCase()
			.split(/[^\p{L}\p{M}\p{N}]+/u)
			.join(" ")} `;
	return words(text).includes(words(part));
};

/**
 * Above a saved form's tabs on a phone: the title, with the page's status
 * badge beside it, and two values worth seeing first. The page head shows the
 * ID there instead of the title, or the doctype when the title is all there is
 * (see frappe.ui.form.get_breadcrumbs). The values are the fields marked In
 * Preview, or the mandatory ones when none is (as in link previews), skipping
 * empty, hidden and unreadable ones and any already in the title or ID.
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

		const title = MobileOverview.title(frm);
		$('<div class="form-mobile-overview__head"></div>')
			.append(
				$('<h2 class="form-mobile-overview__title"></h2>').text(title),
				frm.page.indicator
			)
			.appendTo(this.$wrapper);

		const facts = this.fields()
			.map((df) => ({
				label: __(df.label, null, df.parent),
				value: $("<div>")
					.html(
						frappe.format(
							frm.doc[df.fieldname],
							df,
							{ only_value: true, inline: true },
							frm.doc
						)
					)
					.text()
					.trim(),
			}))
			.filter(({ value }) => value && value !== frm.docname && !in_words(title, value))
			.slice(0, FACTS_SHOWN);

		if (facts.length) {
			const $list = $('<dl class="form-mobile-overview__list"></dl>').appendTo(
				this.$wrapper
			);
			for (const fact of facts) {
				$('<div class="form-mobile-overview__item"></div>')
					.append($("<dt></dt>").text(fact.label), $("<dd></dd>").text(fact.value))
					.appendTo($list);
			}
		}
	}

	fields() {
		const frm = this.frm;
		return frappe.meta.get_display_fields(frm.meta, "in_preview", {
			usable: (df) =>
				!df.hidden &&
				df.fieldname !== frm.meta.title_field &&
				df.fieldname !== "status" &&
				df.fieldname !== "naming_series" &&
				!is_null(frm.doc[df.fieldname]) &&
				frappe.perm.get_field_display_status(df, frm.doc, frm.perm) !== "None",
		});
	}
};
