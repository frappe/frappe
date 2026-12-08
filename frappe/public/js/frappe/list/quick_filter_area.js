/** Modern List View: chips above the list, and the Filter button opens the panel. */
frappe.views.QuickFilterArea = class QuickFilterArea extends frappe.views.FilterArea {
	place_id_filter() {
		const id_filter = this.filter_chips?.chip_of(this.list_view.doctype, "name")?.$wrapper[0];
		if (!id_filter || !this.$mobile_id_filter) return;

		// matchMedia keeps placement in sync with the toolbar media queries in list.scss
		const mobile_layout = window.matchMedia("(max-width: 767.98px)").matches;
		const target = mobile_layout ? this.$mobile_id_filter : this.filter_chips.$wrapper;
		if (id_filter.parentElement === target[0]) return;

		if (mobile_layout) {
			target.append(id_filter);
		} else {
			target.prepend(id_filter);
		}
	}

	setup() {
		// a view with no chips row (Calendar, Dashboard) still opens the panel the user picked
		if (this.list_view.hide_page_form && frappe.defaults.use_filter_panel())
			this.list_view.panel_without_chips = true;
		// chips that fail to set up leave the list, and its Filter button's rows, working
		const { hide_page_form, panel_without_chips } = this.list_view;
		this.ready =
			hide_page_form && !panel_without_chips
				? Promise.resolve()
				: this.make_filter_chips().catch((e) => console.error(e));
		this.make_filter_list();
	}

	add(...args) {
		return super.add(...args).then(() => this.sync_filter_chips(true));
	}

	refresh_list_view() {
		this.sync_filter_chips();
		super.refresh_list_view();
	}

	get_boxes() {
		const fields_dict = this.list_view.page.fields_dict;
		return Object.fromEntries(
			Object.entries(fields_dict).filter(([, field]) => !field.is_filter_chip)
		);
	}

	filter_count() {
		if (!this.filter_chips) return null;
		return frappe.views.ListFilterChips.count_filters(this.get());
	}

	remove(fieldname) {
		const fields_dict = this.get_boxes();

		const drop = () => {
			// a range is two rows on one field; a child table's same-named field stays unless it is the only one
			const rows = this.filter_list.filters.filter(
				(f) => f.field?.df.fieldname == fieldname
			);
			const own = rows.filter(
				(f) => f.fieldselect?.selected_doctype === this.list_view.doctype
			);
			(own.length ? own : rows.slice(0, 1)).forEach((f) => f.remove());
			this.filter_list.apply();
			this.sync_filter_chips(true);
		};
		const run = () =>
			fieldname in fields_dict ? fields_dict[fieldname].set_value("").then(drop) : drop();
		// a chip change still on its way would add its filter back after this; else drop it now,
		// as a remove() followed straight by add() expects
		return this.chips?.pending ? this.chips.queue.then(run) : Promise.resolve(run());
	}

	clear(refresh = true) {
		if (!refresh) {
			this.trigger_refresh = false;
		}

		const promises = [];
		const fields_dict = this.get_boxes();
		for (let key in fields_dict) {
			const field = fields_dict[key];
			promises.push(() => field.set_value(""));
		}
		// a chip change still on its way would add its filter back after this
		return Promise.resolve(this.chips?.pending && this.chips.queue)
			.then(() => frappe.run_serially(promises))
			.then(() => {
				// last, so the filter count drops once, after the toolbar boxes are empty
				this.filter_list.clear_filters();
				this.filter_list.filter_order = [];
				// the chips follow the rows, also when the list isn't refreshed yet
				this.sync_filter_chips(true);
				this.trigger_refresh = true;
				// an empty chip isn't set again, so it no longer refreshes the list itself
				if (refresh) this.debounced_refresh_list_view();
			});
	}

	async make_filter_chips() {
		await frappe.views.load_filter_chips();
		this.chips = new frappe.views.ListFilterChips(this);
		await this.chips.make();
	}

	/** `now` once the rows have settled, so a caller awaiting add() or clear() reads the chips. */
	sync_filter_chips(now) {
		if (!now) return this.chips?.sync();
		this.chips?.sync.cancel();
		// the chips hold the filters at once; the bar is drawn once a clear-then-set has settled
		this.chips?.sync_now({ draw_later: true });
	}

	/** The toolbar is complete: the chips' rows are final. */
	show_chips() {
		this.chips?.show_chips();
	}

	toggle_filter_panel() {
		this.chips?.toggle_panel();
	}

	is_being_edited() {
		return (
			super.is_being_edited() ||
			Boolean(
				this.filter_chips?.open_key ||
					this.chips?.popover?.is_open ||
					this.chips?.sheet?.is_open
			)
		);
	}
};

/** The Classic List View with the Filter Panel: the boxes stay, the panel opens from Filter, both in step. */
frappe.views.PanelFilterArea = class PanelFilterArea extends frappe.views.FilterArea {
	setup() {
		super.setup();
		this.panel_only = true;
		// the panel's chips have no row of their own
		this.list_view.panel_without_chips = true;
		this.ready = this.make_panel().catch((e) => console.error(e));
	}

	async make_panel() {
		await frappe.views.load_filter_chips();
		this.chips = new frappe.views.ListFilterChips(this);
		await this.chips.make();
	}

	/** A panel change: every filter again, each to its box or a row. */
	replace_filters(filters) {
		return this.clear(false).then(() => this.set(filters));
	}

	add(...args) {
		return super.add(...args).then(() => this.chips?.sync());
	}

	refresh_list_view() {
		this.chips?.sync();
		super.refresh_list_view();
	}

	toggle_filter_panel() {
		this.chips?.toggle_panel();
	}

	filter_count() {
		if (!this.chips) return null;
		return frappe.views.ListFilterChips.count_filters(this.get());
	}

	is_being_edited() {
		return (
			super.is_being_edited() ||
			Boolean(this.chips?.popover?.is_open || this.chips?.sheet?.is_open)
		);
	}
};
