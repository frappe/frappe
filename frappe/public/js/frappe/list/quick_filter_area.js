/** A filter area whose Filter button opens the Filter Panel, kept in step with its chips. */
class ChipFilterArea extends frappe.views.FilterArea {
	add(...args) {
		return super.add(...args).then(() => this.sync_filter_chips(!this.panel_only));
	}

	refresh_list_view() {
		this.sync_filter_chips();
		super.refresh_list_view();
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
		this.chips?.sync_now({ draw_later: true });
	}

	toggle_filter_panel() {
		this.chips?.toggle_panel();
	}

	has_chips() {
		return Boolean(this.chips);
	}

	filter_count() {
		if (!this.has_chips()) return null;
		return frappe.views.ListFilterChips.count_filters(this.get());
	}

	is_being_edited() {
		return (
			super.is_being_edited() ||
			Boolean(this.chips?.popover?.is_open || this.chips?.sheet?.is_open)
		);
	}
}

/** Modern List View: chips above the list, and the Filter button opens the panel. */
frappe.views.QuickFilterArea = class QuickFilterArea extends ChipFilterArea {
	place_id_filter() {
		const id_filter = this.filter_chips?.chip_of(this.list_view.doctype, "name")?.$wrapper[0];
		if (!id_filter || !this.$mobile_id_filter) return;

		const mobile_layout = frappe.is_mobile();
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
		// chips that fail to set up leave the list working
		const { hide_page_form, panel_without_chips } = this.list_view;
		this.ready =
			hide_page_form && !panel_without_chips
				? Promise.resolve()
				: this.make_filter_chips().catch((e) => console.error(e));
		this.make_filter_list();
	}

	// the count waits for the chips bar itself, not just its loader
	has_chips() {
		return Boolean(this.filter_chips);
	}

	get_boxes() {
		const fields_dict = this.list_view.page.fields_dict;
		return Object.fromEntries(
			Object.entries(fields_dict).filter(([, field]) => !field.is_filter_chip)
		);
	}

	remove(fieldname) {
		const fields_dict = this.get_boxes();

		const drop = () => {
			// a child table's same-named field stays unless it is the only one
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
		// a chip change still on its way would add its filter back after this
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
				// last, so the filter count drops once
				this.filter_list.clear_filters();
				this.filter_list.filter_order = [];
				this.sync_filter_chips(true);
				this.trigger_refresh = true;
				// an empty chip isn't set again, so it no longer refreshes the list itself
				if (refresh) this.debounced_refresh_list_view();
			});
	}

	show_chips() {
		this.chips?.show_chips();
	}

	is_being_edited() {
		return super.is_being_edited() || Boolean(this.filter_chips?.open_key);
	}
};

/** The Classic List View with the Filter Panel: the boxes stay, the panel opens from Filter, both in step. */
frappe.views.PanelFilterArea = class PanelFilterArea extends ChipFilterArea {
	setup() {
		super.setup();
		this.panel_only = true;
		this.list_view.panel_without_chips = true;
		this.ready = this.make_filter_chips().catch((e) => console.error(e));
	}

	replace_filters(filters) {
		return this.clear(false).then(() => this.set(filters));
	}
};
