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
 * Above a saved form's tabs on a phone: the title, unless the page head
 * already shows it as the ID, and two values worth seeing first. The page head
 * shows the ID and the status badge, or the doctype when the ID is a random
 * hash or UUID (see frappe.ui.form.get_breadcrumbs). The values are the fields marked In
 * Preview, topped up with the mandatory ones, skipping empty, hidden and
 * unreadable ones and any already in the title or ID.
 */
frappe.ui.form.MobileOverview = class MobileOverview {
	constructor(frm) {
		this.frm = frm;
		this.$wrapper = $('<div class="form-mobile-overview hidden-lg"></div>');
		this.attach();
	}

	attach() {
		this.$wrapper.prependTo(this.frm.layout.wrapper.find(".form-page").first());
	}

	static title(frm) {
		return strip_html(__(frappe.model.get_doc_title(frm.doc)));
	}

	static shows_title(frm) {
		return frappe.is_mobile() && !frm.is_new() && !frm.meta.issingle;
	}

	static page_title(frm) {
		return ["hash", "UUID"].includes(frm.meta.autoname) ? __(frm.doctype) : frm.docname;
	}

	refresh() {
		const frm = this.frm;
		this.$wrapper.empty();
		if (!MobileOverview.shows_title(frm)) return;

		const title = MobileOverview.title(frm);
		if (strip_html(frappe.model.get_doc_title(frm.doc)) !== MobileOverview.page_title(frm)) {
			$('<h2 class="form-mobile-overview__title"></h2>').text(title).appendTo(this.$wrapper);
		}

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
		const usable = ({ fieldname }) => {
			const df = frm.get_docfield(fieldname);
			return (
				!df.hidden &&
				!df.hidden_due_to_dependency &&
				fieldname !== frm.meta.title_field &&
				fieldname !== "status" &&
				fieldname !== "naming_series" &&
				!is_null(frm.doc[fieldname]) &&
				frappe.perm.get_field_display_status(df, frm.doc, frm.perm) !== "None"
			);
		};
		const pick = (flag) => frappe.meta.get_display_fields(frm.meta, flag, { usable });
		return [...new Set([...pick("in_preview"), ...pick("reqd")])].map(({ fieldname }) =>
			frm.get_docfield(fieldname)
		);
	}
};
