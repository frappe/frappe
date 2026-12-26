// Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and Contributors
// MIT License. See license.txt

const FACTS_SHOWN = 2;

// whole words only: "INR" is in "Cash - INR", not in "Reinrich"
const includes_words = (text, part) => {
	const normalize_words = (value) =>
		` ${value
			.toLowerCase()
			.split(/[^\p{L}\p{M}\p{N}]+/u)
			.join(" ")} `;
	return normalize_words(text).includes(normalize_words(part));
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
		this.attach_wrapper();
	}

	attach_wrapper() {
		this.$wrapper.prependTo(this.frm.layout.wrapper.find(".form-page").first());
	}

	static get_title(frm) {
		return strip_html(__(frappe.model.get_doc_title(frm.doc)));
	}

	static shows_title(frm) {
		return frappe.is_mobile() && !frm.doc.__islocal && !frm.meta.issingle;
	}

	static get_page_title(frm) {
		return ["hash", "UUID"].includes(frm.meta.autoname) ? __(frm.doctype) : frm.docname;
	}

	refresh() {
		const frm = this.frm;
		this.$wrapper.empty();
		if (!MobileOverview.shows_title(frm)) return;

		const title = MobileOverview.get_title(frm);
		if (
			strip_html(frappe.model.get_doc_title(frm.doc)) !== MobileOverview.get_page_title(frm)
		) {
			$('<h2 class="form-mobile-overview__title"></h2>').text(title).appendTo(this.$wrapper);
		}

		const facts = this.get_fields()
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
			.filter(({ value }) => value && value !== frm.docname && !includes_words(title, value))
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

	get_fields() {
		const frm = this.frm;
		const is_usable = ({ fieldname }) => {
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
		const pick_fields = (flag) =>
			frappe.meta.get_display_fields(frm.meta, flag, { usable: is_usable });
		return [...new Set([...pick_fields("in_preview"), ...pick_fields("reqd")])].map(
			({ fieldname }) => frm.get_docfield(fieldname)
		);
	}
};
