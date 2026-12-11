import { TABBABLE } from "../../ui/components/utils.js";

/** Picks the one field the Gantt groups by; every edit calls `on_change` with the grouping, or null. */
frappe.views.GanttGroupEditor = class GanttGroupEditor {
	/**
	 * @param {Object} opts
	 * @param {string} opts.doctype
	 * @param {Object|null} opts.grouping The current grouping.
	 * @param {boolean} [opts.show_header=true] The title; a host with its own title leaves it out.
	 * @param {frappe.ui.BottomSheet} [opts.sheet] The phone sheet the editor sits in: its pickers open as the sheet's steps.
	 * @param {function} opts.on_change
	 */
	constructor(opts) {
		this.opts = opts;
		this.fields = frappe.views.GanttView.get_groupable_fields(opts.doctype);
		this.grouping = opts.grouping ? structuredClone(opts.grouping) : null;
		this.$el = $('<div class="gantt-group-editor flex flex-col gap-3"></div>');
		if (opts.sheet) this.$el.addClass("gantt-group-editor-sheet");
		this.render();
	}

	/** On a phone the choices open as the sheet's next step; `on_change` gets the new value. */
	make_picker({ focus, title, options, value, on_change, search = false, placeholder }) {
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
		return $('<div class="min-w-0 flex-1"></div>')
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

	get level() {
		return this.grouping?.levels[0];
	}

	set_level(level, focus = null) {
		this.grouping = level ? { ...this.grouping, levels: [level] } : null;
		this.render(focus);
		this.opts.on_change(this.grouping);
	}

	/** Keeps focus in the editor, so Escape still closes the popover. */
	render(focus = null) {
		const active = document.activeElement;
		const had_focus = Boolean(focus) || this.$el[0].contains(active);
		const focus_key =
			focus || (had_focus ? active.closest("[data-focus]")?.dataset.focus : null);

		this.$el.empty();
		if (this.opts.show_header !== false) {
			this.$el.append(
				$('<span class="text-base-medium text-ink-gray-8"></span>').text(__("Grouping"))
			);
		}
		this.$el.append(this.level ? this.make_level() : this.make_start());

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
		if (this.level) return;
		this.$el
			.find('[data-focus="add"]')
			.children()
			.data("es-combobox")
			?.open({ motion: "instant" });
	}

	make_start() {
		return this.field_picker({
			placeholder: __("Pick a field to group by"),
			focus: "add",
		});
	}

	make_level() {
		const in_sheet = Boolean(this.opts.sheet);
		const $levels = $('<div class="flex flex-col gap-2"></div>');
		$levels.append(
			$('<div class="flex items-center gap-2"></div>').append(
				this.row_label(__("Group by")),
				this.field_picker({ value: this.level.fieldname, focus: "field" }),
				in_sheet ? "" : this.order_menu(),
				frappe.ui.button({
					icon: "x",
					tooltip: __("Remove grouping"),
					variant: "ghost",
					size: in_sheet ? "lg" : "sm",
					attrs: { "data-focus": "remove" },
					onclick: () => this.set_level(null),
				})
			)
		);
		// a phone shows no tooltips: the order shows in words, on a line of its own
		if (in_sheet) {
			$levels.append(
				$('<div class="gantt-group-editor-order flex items-center gap-2"></div>').append(
					this.row_label(""),
					this.order_menu()
				)
			);
		}
		return $levels;
	}

	row_label(text) {
		return $(
			'<span class="gantt-group-editor-row-label shrink-0 whitespace-nowrap text-sm text-ink-gray-5"></span>'
		).text(text);
	}

	field_picker({ value = null, placeholder, focus }) {
		const options = [...this.fields]
			.sort((a, b) => b.suggested - a.suggested)
			.map((f) => ({ label: f.label, value: f.fieldname, icon: f.icon }));
		return this.make_picker({
			focus,
			title: __("Group by"),
			options,
			value,
			search: true,
			placeholder: placeholder || __("Pick a field"),
			on_change: (fieldname) => this.set_level({ fieldname, order: "value-asc" }),
		});
	}

	order_menu() {
		const { level } = this;
		const options = this.order_options();
		const current = options.find((o) => o.value === level.order) || options[0];
		const pick = (order) =>
			order !== level.order && this.set_level({ ...level, order }, "order");
		if (this.opts.sheet) {
			return this.make_picker({
				focus: "order",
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
			.attr("data-focus", "order");
	}

	order_options() {
		const has_options = this.fields.find(
			(f) => f.fieldname === this.level.fieldname
		)?.has_options;
		return [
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
	}
};
