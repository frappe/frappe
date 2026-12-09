import "./filter_chips.js";
import { focus_soon, icon_of, scroll_cue, search_keys } from "./filter_pickers.js";
import { is_scan_helper, kind_of, list_of, same_field, std_field } from "./filter_utils.js";

frappe.provide("frappe.ui");

/**
 * @typedef {Object} FilterPanelOpts
 * @property {frappe.ui.FilterChips} chips The bar whose filters the panel edits; the two stay in step.
 * @property {Array<{label: string, table?: boolean, fields: Object[]}>} sections Grouped fields, each with its `doctype`.
 * @property {Object} [focus] { doctype, fieldname } of the field to open on.
 * @property {string} [view] "advanced" to open on the host's own rows.
 * @property {function} [on_pick] Called with the field picked in the list.
 * @property {Object} [advanced] Host editor: `{ element(), on_hide() }` shown in the panel, or `{ open() }`.
 * @property {string[]} [split_by] Fieldnames a board already splits its cards by; the panel does not open on them.
 */

const icon = (name) => frappe.utils.icon(name, "sm", "", "", "", true);

frappe.ui.FilterPanel = class FilterPanel {
	/** @param {FilterPanelOpts} opts */
	constructor(opts = {}) {
		this.opts = opts;
		this.chips = opts.chips;
		this.$wrapper = $('<div class="es-filter-panel"></div>');
		this.$fields = $('<div class="es-filter-panel__fields"></div>').appendTo(this.$wrapper);
		this.$pane = $(
			'<section class="es-filter-panel__pane flex flex-1 flex-col min-w-0"></section>'
		).appendTo(this.$wrapper);
		this.$advanced = $(
			'<section class="es-filter-panel__advanced-view flex flex-1 flex-col min-w-0" tabindex="-1"></section>'
		)
			.attr("aria-label", __("Advanced filters"))
			.prop("hidden", true)
			.appendTo(this.$wrapper);

		this.make_field_list();
		this.on_chips = () => this.refresh();
		this.chips.on_render(this.on_chips);

		if (opts.view === "advanced" && opts.advanced) {
			this.current = this.all_fields().find((df) => same_field(df, opts.focus));
			this.show_advanced();
		} else {
			const asked = this.all_fields().find((df) => same_field(df, opts.focus));
			this.select(asked || this.start_field(), { focus: !!asked });
			if (!asked) focus_soon(this.$search[0]);
		}
	}

	// Up/Down light a field from the search; Enter, or Right (Left in RTL) at the text's end, opens it
	make_field_keys() {
		this.keys = search_keys(this.$fields[0], ".es-menu__item", this.$search[0]);
		this.$search.on("keydown", (e) => {
			const input = e.currentTarget;
			const into = frappe.utils.is_rtl() ? "ArrowLeft" : "ArrowRight";
			if (e.isDefaultPrevented() || e.originalEvent?.isComposing || e.keyCode === 229)
				return;
			if (e.key === "Enter" && input.value.trim()) {
				e.preventDefault();
				this.shown_rows()[0]?.$row.trigger("click");
			} else if (e.key === into && input.selectionStart === input.value.length) {
				// with text typed, the first field found is the one to go into
				const lit =
					this.keys.lit() || (input.value.trim() && this.shown_rows()[0]?.$row[0]);
				if (!lit) return;
				e.preventDefault();
				lit.click();
			}
		});
	}

	// Left (Right in RTL) goes back to the field, unless it moves a caret, slider, calendar or pills
	make_back_key() {
		this.$pane.on("keydown", (e) => {
			const back = frappe.utils.is_rtl() ? "ArrowRight" : "ArrowLeft";
			if (e.key !== back || e.isDefaultPrevented() || e.altKey || e.shiftKey) return;
			const el = e.target;
			const caret = el.matches("input:not([type=range]), textarea") && el.selectionEnd > 0;
			if (caret || el.matches("input[type=range]")) return;
			if (el.closest(".air-datepicker, .es-tab-buttons, [aria-expanded='true']")) return;
			e.preventDefault();
			// From before To, hours before minutes: the box's earlier part first
			const box = el.closest(".es-filter-picker__condition");
			const parts = box ? [...box.querySelectorAll("input:not([type=range])")] : [];
			const before = parts[parts.indexOf(el) - 1];
			if (before) {
				before.focus();
				before.setSelectionRange?.(before.value.length, before.value.length);
				return;
			}
			this.$search.trigger("focus");
			const at = this.shown_rows().findIndex((row) => same_field(row.df, this.current));
			if (at >= 0) this.keys.first(at + 1);
		});
	}

	all_fields() {
		return this.opts.sections.flatMap((section) => section.fields);
	}

	start_field() {
		const typed = (df) => {
			const field = this.chips.field_of(df.doctype, df.fieldname) || df;
			return field.typed || kind_of(field) === "text";
		};
		// a board's column field already splits its cards: it isn't where the panel opens
		const split = (df) =>
			df.doctype === this.chips.doctype && this.opts.split_by?.includes(df.fieldname);
		const fields = this.all_fields().filter((df) => !typed(df) && !split(df));
		const find = (key) => fields.find((df) => same_field(df, key));
		const filtered = this.chips.filters.map(([doctype, fieldname]) => ({
			doctype,
			fieldname,
		}));
		return (
			filtered.map(find).filter(Boolean).pop() ||
			find({ doctype: this.chips.doctype, fieldname: "status" }) ||
			this.chips.fields.map(find).find(Boolean) ||
			fields[0] ||
			this.all_fields()[0]
		);
	}

	count_of(df) {
		const rules = this.chips.rules_for(df);
		if (rules.length === 1 && ["in", "not in"].includes(rules[0][0])) {
			return list_of(rules[0][1]).length;
		}
		return rules.length;
	}

	make_field_list() {
		const $search = $('<label class="es-filter-panel__search"></label>').appendTo(
			this.$fields
		);
		this.$search = $('<input type="text" autocomplete="off">').attr({
			placeholder: __("Search fields"),
			"aria-label": __("Search fields"),
		});
		// a phone's keyboard stays down; the next tap in the box brings it back
		const $clear = frappe.ui
			.button({ icon: "x", size: "xs", variant: "ghost", tooltip: __("Clear search") })
			.addClass("es-filter-panel__search-clear")
			.prop("hidden", true)
			.on("click", () => {
				this.$search.val("").trigger("input");
				if (frappe.is_mobile()) this.$search.trigger("blur");
				else this.$search.trigger("focus");
			});
		$search.append(icon("search"), this.$search, $clear);
		this.$list = $('<div class="es-filter-panel__list" role="listbox" tabindex="-1"></div>')
			.attr("aria-label", __("Fields"))
			.appendTo(this.$fields);
		this.$empty = $('<div class="es-menu__empty" hidden></div>');

		this.$applied = $(
			'<div class="es-filter-panel__group es-filter-panel__applied flex flex-col gap-0.5" role="group" hidden></div>'
		)
			.attr("aria-label", __("Applied"))
			.appendTo(this.$list);
		$('<div class="es-menu__group-label es-filter-panel__group-label"></div>')
			.text(__("Applied"))
			.append(
				frappe.ui
					.button({
						label: __("Clear all"),
						variant: "ghost",
						size: "xs",
						onclick: () => {
							// the open picker saves what it still holds first, so Clear all has the last word
							this.picker?.destroy?.();
							this.picker = null;
							this.chips.set_filters([]);
							this.select(this.current, { focus: false });
						},
					})
					.addClass("es-filter-panel__clear-all")
			)
			.appendTo(this.$applied);

		this.rows = [];
		for (const section of this.opts.sections) {
			const $group = $(
				'<div class="es-filter-panel__group flex flex-col gap-0.5" role="group"></div>'
			)
				.attr("aria-label", section.label)
				.appendTo(this.$list);
			const $label = $(
				'<div class="es-menu__group-label es-filter-panel__group-label"></div>'
			)
				.text(section.label)
				.appendTo($group);
			if (section.table) $label.append(icon("table-2"));
			for (const df of section.fields) {
				const $row = $(
					'<button type="button" class="es-menu__item" role="option" tabindex="-1"></button>'
				)
					.append(icon(icon_of(df)))
					.append($('<span class="es-menu__label"></span>').text(df.label))
					.append('<span class="es-filter-panel__count"></span>')
					.append(
						$('<span class="es-filter-panel__unset"></span>')
							.attr("title", __("Clear filter"))
							.append(icon("x"))
					)
					.on("click", (e) => {
						if (e.target.closest(".es-filter-panel__unset")) return this.unset(df);
						// a phone's keyboard goes down, so the field's values can be tapped
						if (frappe.is_mobile()) this.$search.trigger("blur");
						this.select(df);
						this.opts.on_pick?.(df);
					})
					.appendTo($group);
				this.rows.push({ df, $row, section, $group });
			}
		}
		this.$list.append(this.$empty);
		this.stop_tooltips = frappe.ui.Tooltip.delegate(this.$list, ".es-menu__label", {
			only_on_overflow: true,
		});
		this.cue = scroll_cue(this.$list[0]);
		this.cue();

		this.$search.on("input", () => {
			$clear.prop("hidden", !this.$search.val());
			this.search();
		});
		this.make_field_keys();
		this.make_back_key();

		if (this.opts.advanced) {
			this.$advanced_row = $(
				'<button type="button" class="es-menu__item" tabindex="-1"></button>'
			)
				.append(icon("sliders-horizontal"))
				.append($('<span class="es-menu__label"></span>').text(__("Advanced filters")))
				// a click (detail 1+) has no ring to carry to Back; Enter from the search does
				.on("click", (e) => this.show_advanced({ keyboard: !e.detail }));
			$('<div class="es-filter-panel__footer"></div>')
				.append(this.$advanced_row)
				.appendTo(this.$fields);
		}
		this.update_counts();
	}

	search() {
		const query = this.$search.val().trim().toLowerCase();
		for (const row of this.rows) {
			const text = `${row.df.label} ${row.section.label}`.toLowerCase();
			row.$row.prop("hidden", !!query && !text.includes(query));
		}
		this.rank(query);
		this.hide_empty_groups();
		this.$list.scrollTop(0);
		const none = this.rows.every((row) => row.$row.prop("hidden"));
		const typed = this.$search.val().trim();
		this.$empty.text(__("No results for {0}", [typed])).prop("hidden", !none);
		this.cue();
		this.keys.reset();
		// on a phone, list and picker share the screen: show the one field left while typing goes on
		const shown = this.shown_rows();
		if (
			frappe.is_mobile() &&
			query &&
			shown.length === 1 &&
			!same_field(shown[0].df, this.current)
		) {
			this.select(shown[0].df, { focus: false });
			this.opts.on_pick?.(shown[0].df);
		} else if (!frappe.is_mobile()) {
			// once typing pauses: each field shown loads its values from the server
			this.follow_search();
		}
	}

	// the field on the right is one the search hid: the first one it found takes its place
	follow_search = frappe.utils.debounce(() => {
		if (this.gone) return;
		const shown = this.shown_rows();
		if (shown.length && !shown.some((row) => same_field(row.df, this.current))) {
			this.select(shown[0].df, { focus: false });
		}
	}, 200);

	shown_rows() {
		if (!this.row_of) this.row_of = new Map(this.rows.map((row) => [row.$row[0], row]));
		return this.$list
			.find(".es-menu__item:not([hidden])")
			.toArray()
			.map((el) => this.row_of.get(el));
	}

	// while searching: one list, best named first, each row naming its group
	rank(query) {
		if (!this.$results) {
			this.$results = $(
				'<div class="es-filter-panel__group es-filter-panel__results flex flex-col gap-0.5" role="group"></div>'
			)
				.attr("aria-label", __("Fields found"))
				.prependTo(this.$list);
		}
		if (!query) {
			for (const row of this.rows) {
				row.$row.children(".es-menu__label").removeAttr("data-where");
			}
			return this.place_rows();
		}
		for (const row of this.rows) {
			// drawn by CSS, so the label's own text (its tooltip, its search) stays the field's name
			// a table and a form section can share a name ("Items")
			const { label, table } = row.section;
			row.$row
				.children(".es-menu__label")
				.attr("data-where", table ? __("{0} table", [label]) : label);
		}
		const score = (row) => {
			const label = String(row.df.label).toLowerCase();
			if (label === query) return 0;
			if (label.startsWith(query)) return 1;
			if (label.split(/\s+/).some((word) => word.startsWith(query))) return 2;
			return 3;
		};
		this.rows
			.map((row, i) => ({ row, i, score: score(row) }))
			.sort((a, b) => a.score - b.score || a.i - b.i)
			.forEach(({ row }) => this.$results.append(row.$row));
	}

	update_counts() {
		const badge = ($el, count) => {
			$el.html(
				count
					? frappe.ui.badge.html({
							label: String(count),
							size: "sm",
							variant: "outline",
					  })
					: ""
			);
		};
		let moved = false;
		for (const row of this.rows) {
			const count = this.count_of(row.df);
			if (row.count === count) continue;
			moved ||= !row.count !== !count;
			row.count = count;
			row.$row.toggleClass("is-filtered", count > 0);
			badge(row.$row.find(".es-filter-panel__count"), count);
		}
		// a search shows one ranked list; the rows go back in place when it ends
		if (moved && !this.$search.val().trim()) {
			this.place_rows();
			this.hide_empty_groups();
			this.cue?.();
		}
	}

	// a filtered field shows only under Applied, the rest in their own sections
	place_rows() {
		for (const row of this.rows) (row.count ? this.$applied : row.$group).append(row.$row);
	}

	hide_empty_groups() {
		this.$list.find(".es-filter-panel__group").each((i, group) => {
			$(group).prop("hidden", !$(group).find(".es-menu__item:not([hidden])").length);
		});
	}

	unset(df) {
		const open = same_field(df, this.current);
		if (open) {
			this.picker?.destroy?.();
			this.picker = null;
		}
		this.chips.set_rules(df.doctype, df.fieldname, []);
		if (open) this.select(df, { focus: false });
	}

	refresh() {
		this.update_counts();
		if (this.current) {
			this.$clear?.prop(
				"hidden",
				!this.chips.rules_of(this.current.doctype, this.current.fieldname).length
			);
		}
	}

	select(df, { focus = true } = {}) {
		if (!df) return;
		this.current = df;
		for (const row of this.rows) {
			const current = same_field(row.df, df);
			row.$row.attr({
				"aria-current": current ? "true" : null,
				"aria-selected": current ? "true" : "false",
			});
			// once on the page, so a field low in a long list scrolls into view
			if (current) {
				requestAnimationFrame(() => row.$row[0].scrollIntoView?.({ block: "nearest" }));
			}
		}
		this.picker?.destroy?.();
		this.$pane.empty().attr("aria-label", df.label);

		const $head = $('<header class="es-filter-panel__head"></header>').appendTo(this.$pane);
		$head.append(
			$('<h3 class="es-filter-panel__title truncate"></h3>').text(
				df.table_label ? __("{0} ({1})", [df.label, df.table_label]) : df.label
			)
		);
		const hint = this.hint_of(df);
		if (hint)
			$head.append($('<span class="es-filter-panel__hint truncate"></span>').text(hint));
		this.$clear = frappe.ui
			.button({
				label: __("Clear"),
				variant: "ghost",
				onclick: () => {
					// the picker saves what it still holds first, so Clear has the last word
					this.picker?.destroy?.();
					this.picker = null;
					this.chips.set_rules(df.doctype, df.fieldname, []);
					this.select(df);
				},
			})
			.appendTo($head);

		this.picker = this.chips.picker_for(df, {
			on_advanced: this.opts.advanced ? () => this.show_advanced() : null,
			hint:
				this.opts.advanced && df.fieldtype === "Datetime"
					? __("To filter by time, use Advanced filters")
					: "",
			autofocus: focus,
			// the header's Clear does it for every field
			clear: false,
		});
		$(
			'<div class="es-filter-panel__picker flex flex-1 flex-col min-h-0 overflow-y-auto"></div>'
		)
			.append(this.picker)
			.appendTo(this.$pane);
		this.refresh();
	}

	hint_of(df) {
		const section = this.rows.find((row) => same_field(row.df, df))?.section;
		return section?.table ? __("{0} table · any row", [section.label]) : "";
	}

	show_advanced({ keyboard = true } = {}) {
		if (this.opts.advanced.open) return this.opts.advanced.open();
		this.picker?.destroy?.();
		this.picker = null;
		this.$fields.prop("hidden", true);
		this.$pane.prop("hidden", true);
		this.$advanced.prop("hidden", false).empty();
		this.$wrapper.attr("data-view", "advanced");
		const $head = $('<header class="es-filter-panel__head"></header>').appendTo(
			this.$advanced
		);
		const $back = frappe.ui.button({
			icon: "arrow-left",
			variant: "ghost",
			css_class: "es-filter-panel__back",
			title: __("Back to fields"),
			onclick: () => this.hide_advanced(),
		});
		$head.append(
			$back,
			$('<h3 class="es-filter-panel__title truncate"></h3>').text(__("Advanced filters"))
		);
		const $body = $('<div class="es-filter-panel__advanced-body p-3"></div>')
			.append(this.opts.advanced.element())
			.appendTo(this.$advanced);
		// capture phase, while the removed row's button is still in the body
		$body[0].addEventListener(
			"click",
			(e) => {
				if (!e.target.closest(".remove-filter")) return;
				requestAnimationFrame(() => {
					if (!this.$advanced[0].contains(document.activeElement)) {
						$body.find(".add-filter").trigger("focus");
					}
				});
			},
			true
		);
		this.advanced_shown = true;
		focus_soon(keyboard ? $back[0] : this.$advanced[0]);
	}

	hide_advanced() {
		if (!this.leave_advanced()) return;
		this.select(this.current || this.all_fields()[0], { focus: false });
		focus_soon(this.$search[0]);
	}

	leave_advanced() {
		if (!this.advanced_shown) return false;
		this.advanced_shown = false;
		// the rows are the host's: detach, so its handlers stay on them
		this.$advanced.children().detach();
		this.$advanced.prop("hidden", true);
		this.$wrapper.removeAttr("data-view");
		this.opts.advanced.on_hide?.();
		this.$fields.prop("hidden", false);
		this.$pane.prop("hidden", false);
		return true;
	}

	destroy() {
		this.gone = true;
		this.stop_tooltips?.();
		this.picker?.destroy?.();
		this.leave_advanced();
		this.chips.off_render(this.on_chips);
	}

	/** Fields the Advanced field picker allows, in their Filter Group or form section; standard and table fields grouped apart. */
	static sections_for(doctype) {
		// the Advanced rows' own rule for which fields can be filtered: permissions, child tables
		const list = Object.assign(Object.create(frappe.ui.FieldSelect.prototype), {
			doctype,
			options: [],
			fields_by_name: {},
			table_fields: [],
		});
		list.build_options();

		const meta = frappe.get_meta(doctype);
		const own = new Map(
			list.options.filter((o) => o.doctype === doctype).map((o) => [o.fieldname, o])
		);
		const sections = [{ label: __("Details"), fields: [] }];
		const named = new Map([[sections[0].label, sections[0]]]);
		const section_named = (label) => {
			if (!named.has(label)) {
				named.set(label, { label, fields: [] });
				sections.push(named.get(label));
			}
			return named.get(label);
		};
		let current = sections[0];
		for (const df of meta.fields) {
			if (["Section Break", "Tab Break"].includes(df.fieldtype)) {
				if (df.label) current = section_named(__(df.label, null, doctype));
				continue;
			}
			// passwords are hashed, scan boxes only fill other fields, lft/rgt/old_parent are tree bookkeeping
			const unmatched =
				df.fieldtype === "Password" ||
				is_scan_helper(df) ||
				["lft", "rgt", "old_parent"].includes(df.fieldname);
			if (!own.has(df.fieldname) || unmatched) continue;
			const section = df.filter_group
				? section_named(__(df.filter_group, null, doctype))
				: current;
			section.fields.push({ ...df, doctype, label: own.get(df.fieldname).label });
			own.delete(df.fieldname);
		}
		// a record's row number (idx) only means something inside a child table
		const standard = [...own.values()]
			.filter((o) => o.fieldname !== "idx")
			.map((o) => ({ ...std_field(doctype, o.fieldname), doctype }))
			.filter((df) => df.fieldtype);
		const id = standard.findIndex((df) => df.fieldname === "name");
		if (id !== -1) sections[0].fields.unshift(...standard.splice(id, 1));

		const tables = new Map();
		for (const o of list.options.filter((o) => o.doctype !== doctype)) {
			const df = frappe.meta.get_docfield(o.doctype, o.fieldname);
			if (!df || is_scan_helper(df)) continue;
			const group = o.group || __(o.doctype);
			if (!tables.has(group)) tables.set(group, []);
			tables
				.get(group)
				.push({ ...df, doctype: o.doctype, label: o.label, table_label: group });
		}
		for (const [label, fields] of tables) sections.push({ label, table: true, fields });
		if (standard.length) section_named(__("Activity")).fields.push(...standard);

		return sections.filter((section) => section.fields.length);
	}
};

export default frappe.ui.FilterPanel;
