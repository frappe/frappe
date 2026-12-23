export default class GridSelectionBar {
	constructor(grid) {
		this.grid = grid;
		this.custom_actions = new Map();
		this.hidden_actions = new Set();
		this.make();
		this.grid.wrapper.on("change", () => this.debounced_refresh());
		this.grid.wrapper.on("change", ".grid-row-check", () => this.refresh());
	}

	add_action({ label, icon, theme, action }) {
		this.custom_actions.set(label, {
			label,
			icon,
			theme,
			onclick: () => action(this.grid.get_selected_children(), this.grid),
		});
		this.refresh_visible_actions();
	}

	toggle_action(name, show) {
		if (show) {
			this.hidden_actions.delete(name);
		} else {
			this.hidden_actions.add(name);
		}
		this.refresh_visible_actions();
	}

	refresh() {
		const count = this.grid.get_selected_children().length;
		this.grid.wrapper.toggleClass("grid-has-selection", count > 0);
		this.$label.text(count === 1 ? __("1 row selected") : __("{0} rows selected", [count]));
		this.$select_all.prop("disabled", count === this.grid.data.length);
		this.refresh_actions();
		this.refresh_pager();
		this.grid.trigger_selection_change();
	}

	refresh_visible_actions() {
		if (this.grid.wrapper.hasClass("grid-has-selection")) {
			this.refresh_actions();
		}
	}

	refresh_actions() {
		const actions = this.get_actions().filter((item) => !item.condition || item.condition());
		this.render_buttons(actions);
		this.$menu.add(this.$divider).toggleClass("hidden", !actions.length);
	}

	debounced_refresh = frappe.utils.debounce(() => this.refresh(), 100);

	select_all(checked) {
		this.grid.data.forEach((doc) => (doc.__checked = checked ? 1 : 0));
		this.grid.grid_rows.forEach((row) => row.refresh_check());
		this.grid.grid_pagination.update_select_all_checkbox();
		this.grid.setup_toolbar();
		this.refresh();
	}

	go_to_page(step) {
		const pagination = this.grid.grid_pagination;
		pagination.go_to_page(cint(pagination.page_index) + step);
		this.refresh_pager();
	}

	delete_rows() {
		const count = this.grid.get_selected_children().length;
		if (count < this.grid.data.length) {
			this.grid.delete_rows();
			return;
		}
		frappe.confirm(__("Are you sure you want to delete all {0} rows?", [count]), () =>
			this.grid.delete_rows()
		);
	}

	get_actions() {
		const { grid } = this;
		const editable = grid.is_editable();
		const can_add_rows = editable && !(grid.cannot_add_rows || grid.df.cannot_add_rows);

		const built_in = {
			edit: editable &&
				grid.frm &&
				grid.meta?.allow_bulk_edit && {
					label: __("Edit"),
					icon: "pen",
					onclick: () => grid.bulk_edit_rows(),
				},
			duplicate: can_add_rows && {
				label: __("Duplicate"),
				icon: "copy",
				onclick: () => grid.duplicate_rows(),
			},
			delete: editable &&
				!grid.df.cannot_delete_rows && {
					label: __("Delete"),
					icon: "trash",
					theme: "red",
					onclick: () => this.delete_rows(),
				},
		};

		const visible = Object.entries(built_in)
			.filter(([name, item]) => item && !this.hidden_actions.has(name))
			.map(([, item]) => item);
		return [
			...this.custom_actions.values(),
			...visible,
			{
				label: __("Select All"),
				icon: "list-checks",
				condition: () =>
					frappe.is_mobile() && grid.get_selected_children().length < grid.data.length,
				onclick: () => this.select_all(true),
			},
		];
	}

	render_buttons(actions) {
		this.$buttons.empty().append(actions.map((action) => this.make_action_button(action)));
	}

	refresh_pager() {
		const { page_index, page_length } = this.grid.grid_pagination;
		const total_pages = Math.ceil(this.grid.data.length / page_length);

		this.$pager.toggle(total_pages > 1);
		this.$page.text(__("{0} of {1}", [page_index, total_pages]));
		this.$prev.prop("disabled", page_index <= 1);
		this.$next.prop("disabled", page_index >= total_pages);
	}

	make() {
		this.$label = $(`<span class="grid-selection-label" dir="auto"></span>`);
		this.$select_all = this.make_button({
			label: __("Select All"),
			css_class: "grid-selection-select-all",
			onclick: () => this.select_all(true),
		});

		this.$buttons = $(`<div class="grid-selection-buttons"></div>`);
		this.$menu = frappe.ui.dropdown({
			button: {
				icon: "ellipsis",
				variant: "ghost",
				tooltip: __("Actions"),
				css_class: "grid-selection-menu",
			},
			options: () => this.get_actions(),
			side: "top",
			align: "start",
		});
		this.$divider = frappe.ui.divider({
			orientation: "vertical",
			flex_item: true,
			css_class: "grid-selection-divider",
		});

		this.$wrapper = $(`<div class="grid-selection-bar"></div>`)
			.append(
				$(`<div class="grid-selection-summary"></div>`).append(this.$label),
				this.make_pager(),
				$(`<div class="grid-selection-actions"></div>`).append(
					this.$buttons,
					this.$menu,
					this.$divider,
					this.$select_all,
					this.make_button({
						icon: "x",
						tooltip: __("Clear selection"),
						onclick: () => this.select_all(false),
					})
				)
			)
			.appendTo(this.grid.wrapper.find(".grid-selection-scope"));
	}

	make_pager() {
		const rtl = frappe.utils.is_rtl();
		this.$page = $(`<span class="grid-selection-page"></span>`);
		this.$prev = this.make_button({
			icon: rtl ? "chevron-right" : "chevron-left",
			tooltip: __("Previous page"),
			onclick: () => this.go_to_page(-1),
		});
		this.$next = this.make_button({
			icon: rtl ? "chevron-left" : "chevron-right",
			tooltip: __("Next page"),
			onclick: () => this.go_to_page(1),
		});

		this.$pager = $(`<div class="grid-selection-pager"></div>`).append(
			this.$prev,
			this.$page,
			this.$next
		);
		return this.$pager;
	}

	make_action_button({ label, icon, theme, onclick }) {
		if (icon) {
			return this.make_button({ icon, theme, tooltip: label, onclick });
		}
		return this.make_button({ label, theme, onclick });
	}

	make_button(opts) {
		return frappe.ui.button({ variant: "ghost", ...opts });
	}
}
