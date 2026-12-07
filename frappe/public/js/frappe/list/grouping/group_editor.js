import { TABBABLE } from "../../ui/components/utils.js";
import { get_currency_doc, get_ranked_field, get_total_field, strip_currency } from "./totals";

/** Every edit calls `on_change` with the new grouping, or null once no level is left. */
export default class GroupEditor {
	/**
	 * @param {Object} opts
	 * @param {string} opts.doctype
	 * @param {Object|null} opts.grouping The current grouping.
	 * @param {Array} opts.columns The DocFields of the list's columns: the number ones can show totals.
	 * @param {Array} [opts.filters] The list's filters: a list of one company names its currency.
	 * @param {boolean} [opts.show_header=true] The title; a host with its own title leaves it out.
	 * @param {frappe.ui.BottomSheet} [opts.sheet] The phone sheet the editor sits in: its pickers open as the sheet's steps.
	 * @param {function} opts.on_change
	 */
	constructor(opts) {
		this.opts = opts;
		const { ListView } = frappe.views;
		this.fields = ListView.get_groupable_fields(opts.doctype);
		this.number_fields = (opts.columns || []).filter(
			(df) => frappe.model.is_numeric_field(df) && ListView.can_read_field(opts.doctype, df)
		);
		this.grouping = opts.grouping ? structuredClone(opts.grouping) : null;
		this.$el = $('<div class="group-editor flex flex-col gap-3"></div>');
		if (opts.sheet) this.$el.addClass("group-editor-sheet");
		this.render();
	}

	/** On a phone the choices open as the sheet's next step; `on_change` gets the new value. */
	make_picker({
		focus,
		title,
		options,
		value,
		on_change,
		search = false,
		placeholder,
		css_class,
	}) {
		const combobox = new frappe.ui.Combobox({
			options,
			value,
			placeholder,
			hide_search: !search,
			clear_button: false,
			before_open: () => {
				if (!this.opts.sheet) return true;
				this.pick_step({ title, options, value, on_pick: on_change, search });
				return false;
			},
			on_change: (picked) => {
				// Backspace clears the picker, but it keeps its value until another is picked
				if (picked == null) return combobox.set_value(value);
				if (picked !== value) on_change(picked);
			},
		});
		return $("<div></div>")
			.addClass(css_class || "min-w-0 flex-1")
			.attr("data-focus", focus)
			.append(combobox.$trigger);
	}

	pick_step({ title, options, value, on_pick, search = false }) {
		const sheet = this.opts.sheet;
		const rows = (query = "") =>
			options
				.filter((o) => o.label.toLowerCase().includes(query.toLowerCase()))
				.map((o) => ({
					label: o.label,
					icon: o.icon,
					selected: o.value === value,
					onclick: () => {
						sheet.pop();
						if (o.value !== value) on_pick(o.value);
						return false;
					},
				}));
		const $search =
			search &&
			$('<input type="search" class="form-control">')
				.attr({ placeholder: __("Search fields"), "aria-label": __("Search fields") })
				.on("input", () => sheet.set_options(rows($search.val())));
		sheet.push({ title, header: $search || undefined, options: rows() });
	}

	size(in_sheet) {
		return this.opts.sheet ? in_sheet : "sm";
	}

	get levels() {
		return this.grouping?.levels || [];
	}

	field(fieldname) {
		return this.fields.find((f) => f.fieldname === fieldname);
	}

	change(grouping, focus = null) {
		this.grouping = grouping?.levels.length ? grouping : null;
		this.render(focus);
		this.opts.on_change(this.grouping);
	}

	set_levels(levels, focus = null) {
		this.change({ ...(this.grouping || this.new_grouping()), levels }, focus);
	}

	new_level(fieldname) {
		return { fieldname, order: "value-asc" };
	}

	with_level(index, level) {
		return this.levels.map((l, i) => (i === index ? level : l));
	}

	set_option(key, value) {
		this.change({ ...this.grouping, [key]: value });
	}

	new_grouping() {
		const totals = Object.fromEntries(
			this.number_fields.map((df) => [
				df.fieldname,
				df.fieldtype === "Percent" ? "avg" : "sum",
			])
		);
		return { levels: [], totals, show_empty: 0, hide_grouped_columns: 1 };
	}

	/** Keeps focus in the editor, so Escape still closes the popover. */
	render(focus = null) {
		const active = document.activeElement;
		const had_focus = Boolean(focus) || this.$el[0].contains(active);
		const focus_key =
			focus || (had_focus ? active.closest("[data-focus]")?.dataset.focus : null);
		const in_dialog = this.opts.show_header === false;

		this.$el.empty();
		if (!in_dialog) this.$el.append(this.make_header());
		if (this.levels.length) {
			// a dialog divides its own sections with lines
			this.$el.append(
				this.make_levels(),
				in_dialog ? "" : frappe.ui.divider(),
				this.make_options()
			);
		} else {
			this.$el.append(this.make_start());
		}

		if (!had_focus) return;
		const find = (key) => {
			const $el = this.$el.find(`[data-focus="${key}"]`).first();
			return $el.is(TABBABLE) ? $el : $el.find(TABBABLE).first();
		};
		[find(focus_key), find("add"), this.$el.find(TABBABLE).first()]
			.find(($el) => $el.length)
			?.trigger("focus");
	}

	/** An empty editor opens its field list. */
	open_start() {
		if (this.levels.length) return;
		this.$el
			.find('[data-focus="add"]')
			.children()
			.data("es-combobox")
			?.open({ motion: "instant" });
	}

	make_header() {
		return $('<span class="text-base-medium text-ink-gray-8"></span>').text(__("Grouping"));
	}

	make_start() {
		return this.field_picker({
			placeholder: __("Pick a field to group by"),
			title: __("Group by"),
			focus: "add",
			on_pick: (fieldname) => this.set_levels([this.new_level(fieldname)]),
		});
	}

	make_levels() {
		const $levels = $('<div class="flex flex-col gap-2"></div>');
		this.levels.forEach((level, index) => {
			const in_sheet = Boolean(this.opts.sheet);
			const $row = $('<div class="flex items-center gap-2"></div>').append(
				this.row_label(index ? __("then by") : __("Group by")),
				this.field_picker({
					value: level.fieldname,
					title: index ? __("Then by") : __("Group by"),
					focus: `field-${index}`,
					exclude: index,
					on_pick: (fieldname) =>
						this.set_levels(this.with_level(index, this.new_level(fieldname))),
				}),
				in_sheet ? "" : this.order_menu(level, index),
				frappe.ui.button({
					icon: "x",
					tooltip: __("Remove this level"),
					variant: "ghost",
					size: this.size("lg"),
					attrs: { "data-focus": `remove-${index}` },
					onclick: () => this.set_levels(this.levels.filter((l, i) => i !== index)),
				})
			);
			$levels.append($row);
			// a phone shows no tooltips: the order shows in words, on a line of its own
			if (in_sheet) {
				$levels.append(
					$('<div class="group-editor-order flex items-center gap-2"></div>').append(
						this.row_label(""),
						this.order_menu(level, index)
					)
				);
			}
		});

		if (this.levels.length < this.fields.length) {
			$levels.append(
				$('<div class="group-editor-add flex items-center gap-2"></div>').append(
					this.row_label(__("then by")),
					this.field_picker({
						placeholder: __("Add a sub-group"),
						title: __("Then by"),
						focus: "add",
						exclude: -1,
						on_pick: (fieldname) =>
							this.set_levels([...this.levels, this.new_level(fieldname)]),
					})
				)
			);
		}
		return $levels;
	}

	row_label(text) {
		return $(
			'<span class="group-editor-row-label shrink-0 whitespace-nowrap text-sm text-ink-gray-5"></span>'
		).text(text);
	}

	/** A field used by another level is left out. */
	field_picker({ value = null, placeholder, title, focus, exclude = -1, on_pick }) {
		const used = this.levels.filter((l, i) => i !== exclude).map((l) => l.fieldname);
		const options = this.fields
			.filter((f) => !used.includes(f.fieldname))
			.sort((a, b) => b.suggested - a.suggested)
			.map((f) => ({ label: f.label, value: f.fieldname, icon: f.icon }));
		return this.make_picker({
			focus,
			title,
			options,
			value,
			search: true,
			placeholder: placeholder || __("Pick a field"),
			on_change: on_pick,
		});
	}

	order_menu(level, index) {
		const options = this.order_options(level);
		const current = options.find((o) => o.value === level.order) || options[0];
		const pick = (order) =>
			order !== level.order &&
			this.set_levels(this.with_level(index, { ...level, order }), `order-${index}`);
		if (this.opts.sheet) {
			return this.make_picker({
				focus: `order-${index}`,
				title: __("Order of groups"),
				options,
				value: current.value,
				on_change: pick,
			});
		}
		return frappe.ui
			.dropdown({
				button: {
					icon: current.icon,
					tooltip: __("Order of groups: {0}", [current.label]),
					variant: "ghost",
				},
				align: "end",
				options: () =>
					options.map((o) => ({
						label: o.label,
						icon: o.icon,
						selected: o.value === level.order,
						onclick: () => pick(o.value),
					})),
			})
			.attr("data-focus", `order-${index}`);
	}

	order_options(level) {
		const has_options = this.field(level.fieldname)?.has_options;
		const options = [
			{
				label: has_options ? __("Field order") : __("A → Z"),
				value: "value-asc",
				icon: has_options ? "arrow-up-narrow-wide" : "arrow-down-a-z",
			},
			{
				label: has_options ? __("Reverse order") : __("Z → A"),
				value: "value-desc",
				icon: has_options ? "arrow-down-wide-narrow" : "arrow-down-z-a",
			},
			{ label: __("Most rows first"), value: "count-desc", icon: "list-ordered" },
		];
		const ranked = this.ranked_field();
		if (ranked) {
			const label = frappe.meta.get_translated_label(this.opts.doctype, ranked.fieldname);
			options.push({
				label: __("Highest {0} first", [label]),
				value: "sum-desc",
				icon: "sigma",
			});
		}
		return options;
	}

	make_options() {
		const $options = $('<div class="flex flex-col gap-3"></div>');

		// a phone's group rows show no totals
		for (const df of this.opts.sheet ? [] : this.number_fields) {
			const totals = this.grouping.totals || {};
			const options = [
				{ label: __("Sum"), value: "sum" },
				{ label: __("Average"), value: "avg" },
				{ label: __("Hide"), value: "hide" },
			];
			const value = totals[df.fieldname] || "hide";
			const set_total = (fn) => {
				const next = { ...totals };
				if (fn === "hide") delete next[df.fieldname];
				else next[df.fieldname] = fn;
				this.set_option("totals", next);
			};
			const label = __("{0} on group rows", [this.total_label(df)]);
			const picker = this.make_picker({
				focus: `total-${df.fieldname}`,
				title: label,
				options,
				value,
				css_class: "group-editor-total",
				on_change: set_total,
			});
			$options.append(this.option_row(label, picker));
		}

		const can_show_empty = this.levels.some((l) => this.field(l.fieldname)?.has_options);
		$options.append(
			can_show_empty
				? this.checkbox({
						key: "show_empty",
						label: __("Show empty groups"),
						description: __("Show every option, even with no rows"),
				  })
				: "",
			this.checkbox({
				key: "hide_grouped_columns",
				label: __("Hide grouped columns"),
				description: __("The group row already shows the value"),
			})
		);
		return $options;
	}

	ranked_field() {
		return get_ranked_field(
			this.opts.doctype,
			this.number_fields,
			this.grouping.totals || {},
			this.opts.filters
		);
	}

	/**
	 * A total in the company's currency names that currency, like the form does: "Grand Total (INR)";
	 * a column of the company's currency says so, apart from the amount of the same name.
	 */
	total_label(df) {
		const { doctype } = this.opts;
		const label = frappe.meta.get_translated_label(doctype, df.fieldname);
		const source = get_total_field(doctype, df, this.opts.filters);
		const company_currency =
			source === df && df.fieldtype === "Currency" && df.options?.includes(":");
		// "Net Total (Company Currency)" already says so
		if (company_currency && strip_currency(df.label) === df.label) {
			return __("{0} (Company Currency)", [label]);
		}
		if (source === df) return label;
		const doc = get_currency_doc(source, this.opts.filters);
		return __("{0} ({1})", [label, frappe.meta.get_field_currency(source, doc)]);
	}

	option_row(label, $control) {
		return $('<div class="flex items-center justify-between gap-3"></div>').append(
			$('<span class="text-sm text-ink-gray-7"></span>').text(label),
			$control
		);
	}

	checkbox({ key, label, description }) {
		const $row = $(`<div class="checkbox">
			<label>
				<span class="input-area"><input type="checkbox"></span>
				<span class="label-area"></span>
			</label>
			<p class="help-box small text-extra-muted"></p>
		</div>`).attr("data-focus", key);
		$row.find(".label-area").text(label);
		$row.find(".help-box").text(description);
		$row.find("input")
			.prop("checked", Boolean(this.grouping[key]))
			.on("change", (e) => this.set_option(key, e.target.checked ? 1 : 0));
		return $row;
	}
}
