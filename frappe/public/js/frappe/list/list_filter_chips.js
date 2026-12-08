import { GROUP_BY_KEYS, is_scan_helper, std_field } from "../ui/components/filter_utils.js";
import { TABBABLE } from "../ui/components/utils.js";

frappe.provide("frappe.views");

function changed_fields(next, applied) {
	const by_field = (filters) => {
		const map = new Map();
		for (const f of filters) {
			const key = `${f[0]}.${f[1]}`;
			map.set(key, [...(map.get(key) || []), JSON.stringify(f.slice(2))].sort());
		}
		return map;
	};
	const a = by_field(next);
	const b = by_field(applied);
	return [...new Set([...a.keys(), ...b.keys()])].filter(
		(key) => JSON.stringify(a.get(key)) !== JSON.stringify(b.get(key))
	).length;
}

/** Loaded with the filter_chips bundle only where chips are on; `area` is the list's FilterArea. */
let chip_bars = 0;

frappe.views.ListFilterChips = class ListFilterChips {
	/** The Filter button's count: a range is two rows on one field, and counts as one. */
	static count_filters(filters) {
		const range = [">", ">=", "<", "<="];
		return new Set(filters.map((f, i) => (range.includes(f[2]) ? `${f[0]}.${f[1]}` : i))).size;
	}

	constructor(area) {
		this.area = area;
		this.list_view = area.list_view;
		this.pending = 0;
		this.observers = [];
		// its own event namespace: a board's late-made chips can go without taking the new ones'
		this.ns = `.filter-chips-${++chip_bars}`;
		this.queue = Promise.resolve();
		// rows can pass through an empty step (cleared, then set from a link); follow once they settle
		this.sync = frappe.utils.debounce(() => this.sync_now(), 80);
	}

	async make() {
		const { area, list_view } = this;
		const { doctype, meta, settings, view_name, is_board } = list_view;
		// a board keeps its own few quick filters, as before: no list configs, ID or title field
		// nor a view with no toolbar (Calendar): its configs' boxes and defaults never applied there
		const configs =
			!is_board &&
			!list_view.hide_page_form &&
			(list_view.custom_filter_configs || settings.custom_filter_configs);
		const custom = configs ? await (typeof configs === "function" ? configs() : configs) : [];
		// a board left while its configs loaded: these chips are no longer wanted
		if (this.gone) return;
		const group_by_fields = is_board
			? []
			: frappe.get_user_settings(doctype)?.group_by_fields || [];
		// a DocField's own `doctype` is "DocField"; the chips need the one it belongs to
		const fields = meta.fields
			.filter(
				(df) =>
					!list_view.panel_without_chips &&
					((!is_board && df.fieldname === meta.title_field) ||
						((df.in_standard_filter || group_by_fields.includes(df.fieldname)) &&
							frappe.model.is_value_type(df.fieldtype))) &&
					!is_scan_helper(df) &&
					!list_view.hidden_chip_fields?.includes(df.fieldname) &&
					frappe.perm.has_perm(doctype, df.permlevel)
			)
			// a board's header stays one row
			.slice(0, is_board ? 4 : undefined)
			.map((df) => ({ ...df, doctype }));
		fields.unshift(...custom.map((df) => ({ ...df, doctype: df.doctype || doctype })));
		fields.sort((a, b) => (a.fieldtype === "Check") - (b.fieldtype === "Check"));
		if (!is_board && !list_view.panel_without_chips && !settings.hide_name_filter) {
			fields.unshift({
				fieldname: "name",
				label: "ID",
				fieldtype: "Data",
				icon: "search",
				doctype,
			});
		}
		// "Customize Quick Filters" can also pick these, which aren't the DocType's own fields
		for (const [key, fieldname] of Object.entries(GROUP_BY_KEYS)) {
			if (!group_by_fields.includes(key)) continue;
			const df = std_field(doctype, fieldname);
			// counting every record's owner is slow on a list too big to count
			fields.push({ ...df, doctype, counts: () => !this.count_is_estimated() });
		}

		const start = (list_view.filters = list_view.filters || []);
		// the Classic boxes own these fields, and their defaults
		for (const df of area.panel_only ? [] : custom) {
			if (df.default == null || df.default === "") continue;
			if (start.some((f) => f[1] === df.fieldname)) continue;
			start.push([df.doctype || doctype, df.fieldname, df.condition || "=", df.default]);
		}

		const conditions = frappe.get_user_settings(doctype, view_name)?.filter_conditions || {};
		// the list's own parser: a Report view's also sets its group-by, which isn't made yet
		const from_link =
			frappe.route_options &&
			frappe.views.ListView.prototype.parse_filters_from_route_options.call(list_view);
		// the phone sheet's draft is a second bar on the same fields, kept off the page
		this.chip_opts = {
			doctype,
			fields: fields.map((df) => ({ ...df, label: __(df.label, null, df.parent) })),
			conditions,
			on_condition: (key, condition) => {
				conditions[key] = condition;
				list_view.save_view_user_settings?.({ filter_conditions: { ...conditions } });
			},
		};
		const chips = (area.filter_chips = new frappe.ui.FilterChips({
			...this.chip_opts,
			filters: from_link?.length ? from_link : start.filter((f) => f.length >= 4),
			onchange: (filters) => this.set_rows(filters),
			on_advanced: (doctype, fieldname) => {
				if (frappe.defaults.use_filter_panel())
					this.open_panel({ view: "advanced", focus: { doctype, fieldname } });
				else if (frappe.is_mobile()) area.filter_list.open_sheet();
				else area.filter_list.popover.open();
			},
			onopen: () => this.close_on_route_change(),
			open_picker: (df) => {
				if (!frappe.is_mobile() || !frappe.defaults.use_filter_panel()) return false;
				this.open_panel({ focus: { doctype: df.doctype, fieldname: df.fieldname } });
				return true;
			},
		}));
		for (const df of area.panel_only ? [] : fields.filter((df) => df.doctype === doctype)) {
			list_view.page.fields_dict[df.fieldname] = chips.box_of(doctype, df.fieldname);
		}
		if (list_view.panel_without_chips) return;
		area.standard_filters_wrapper = list_view.page.page_form.find(".standard-filter-section");
		area.standard_filters_wrapper.append(chips.$wrapper);
		// a list's toolbar buttons come a step later: the chips show once they have their room
		if (!list_view.is_board) {
			chips.$wrapper.css("visibility", "hidden");
			setTimeout(() => this.show_chips(), 1000);
		}
		// the page shows its form row once a field is added; the chips add none
		list_view.page.show_form();
		this.hold_toolbar();
		this.keep_room_for_buttons();
		// the list fills the room the toolbar leaves, which changes as chips wrap
		const fit = frappe.utils.debounce(() => {
			if (list_view.$result?.is(":visible")) list_view.set_result_height?.();
		}, 100);
		this.observers.push(new ResizeObserver(fit));
		this.observers.at(-1).observe(list_view.page.page_form[0]);
	}

	// a kanban that moves to another board makes new chips; these let go of the page
	destroy() {
		this.gone = true;
		this.observers.forEach((observer) => observer.disconnect());
		this.list_view.page.page_form.off(this.ns);
		this.sync.cancel();
		this.popover?.destroy();
		this.popover = null;
		const fields = this.list_view.page.fields_dict;
		for (const [fieldname, field] of Object.entries(fields)) {
			if (field.is_filter_chip && field.chips === this.area.filter_chips)
				delete fields[fieldname];
		}
		this.area.filter_chips?.destroy();
		this.area.filter_chips = null;
	}

	show_chips() {
		this.area.filter_chips?.$wrapper.css("visibility", "");
	}

	// no chip under the pointer moves; held widths settle once it leaves the toolbar
	hold_toolbar() {
		const $form = this.list_view.page.page_form;
		$form.on(`pointerenter${this.ns}`, (e) => {
			if (e.pointerType !== "touch") this.area.filter_chips.hold_widths(true);
		});
		$form.on(`pointerleave${this.ns}`, () => this.area.filter_chips.hold_widths(false));
	}

	keep_room_for_buttons() {
		const chips = this.area.filter_chips.$wrapper[0];
		const buttons = this.list_view.page.page_form.find(".filter-section")[0];
		if (!buttons) return;
		const keep_room = () => {
			const gap = parseFloat(getComputedStyle(chips).columnGap) || 0;
			const button = buttons.querySelector(".filter-button");
			chips.style.setProperty("--filter-section-width", `${buttons.offsetWidth + gap}px`);
			chips.style.setProperty(
				"--filter-section-height",
				`${(button?.offsetHeight || 0) + gap}px`
			);
		};
		// before the first paint too, so the chips don't wrap again once it is measured
		keep_room();
		const pack = this.pack_rows(chips);
		// the toolbar's buttons come in after the chips; once the user acts, a count on Filter moves nothing
		const observer = new ResizeObserver(() => {
			keep_room();
			if (!this.touched) pack?.();
		});
		observer.observe(buttons);
		this.observers.push(observer);
		const touch = () => (this.touched = true);
		document.addEventListener("pointerdown", touch, { once: true, capture: true });
		document.addEventListener("keydown", touch, { once: true, capture: true });
	}

	/** Chips fill each row's room on a list's first frame and when it is resized, not as filters change. */
	pack_rows(bar) {
		if (this.list_view.is_board) return;
		const desktop = window.matchMedia("(min-width: 768px) and (min-height: 500.02px)");
		const room_of = () => {
			const buttons = parseFloat(bar.style.getPropertyValue("--filter-section-width")) || 0;
			return (line) => bar.clientWidth - (line ? 0 : buttons);
		};
		const pack = () => desktop.matches && this.area.filter_chips?.pack(room_of());
		let width = bar.clientWidth;
		const observer = new ResizeObserver(() => {
			if (bar.clientWidth === width) return;
			width = bar.clientWidth;
			pack();
		});
		observer.observe(bar);
		this.observers.push(observer);
		return pack;
	}

	set_rows(filters) {
		this.pending++;
		// beside the classic boxes, the area puts each filter in its box or a row, as it always has
		if (this.area.panel_only) {
			const replace = () => this.area.replace_filters(filters);
			this.queue = this.queue.then(replace, replace).finally(() => {
				this.pending--;
				this.area.debounced_refresh_list_view();
			});
			return this.queue;
		}
		const rebuild = () => {
			const group = this.area.filter_list;
			group.filters.forEach((f) => f.remove());
			group.filters = [];
			group.filter_order = [];
			return group.add_filters(filters);
		};
		// a step that failed doesn't stop the ones after it, nor keep the chips from syncing
		this.queue = this.queue.then(rebuild, rebuild).finally(() => {
			this.pending--;
			this.area.debounced_refresh_list_view();
		});
		return this.queue;
	}

	/** Rows being rebuilt from the chips keep the chips' own filters. */
	sync_now({ draw_later = false } = {}) {
		if (this.pending) return;
		const filters = this.area.panel_only
			? this.area.get()
			: this.area.filter_list.get_filters();
		this.area.filter_chips?.set_filters(filters, { draw_later });
	}

	open_panel({ view, focus } = {}) {
		this.view = { view, focus };
		if (frappe.is_mobile()) {
			if (view === "advanced") return this.area.filter_list.open_sheet();
			return this.open_sheet();
		}
		const button = this.area.filter_button;
		if (!this.popover) {
			this.popover = new frappe.ui.Popover({
				trigger: button,
				// the panel ends where the Filter button's group does, its × included
				anchor: button.parent(),
				content: () => this.make_panel(),
				side: "bottom",
				align: "end",
				css_class: "es-filter-panel-popover",
				on_open: (popover) => {
					this.close_on_route_change();
					popover.panel.addEventListener("keydown", (e) => this.tab_out(e), true);
				},
				on_close: () => {
					this.panel?.destroy();
					this.panel = null;
				},
			});
			// the button's own click handler decides which panel opens
			this.popover.trigger_el.removeEventListener("click", this.popover.ontriggerclick);
		}
		this.popover.close("owner");
		this.popover.open();
	}

	/** Phone picks go to a draft bar so a tap costs no list load; Apply hands it to the rows once. */
	async open_sheet() {
		await frappe.require(["bottom_sheet.bundle.js", "bottom_sheet.bundle.css"]);
		if (!this.sheet) {
			const update = () => {
				const filters = this.draft?.filters || [];
				this.$clear_all?.prop("hidden", !filters.length);
				const changed = changed_fields(filters, this.area.filter_chips.filters);
				const count = new Set(filters.map((f) => `${f[0]}.${f[1]}`)).size;
				this.$apply
					?.prop("disabled", !changed)
					.find(".es-button__label")
					.text(changed && count ? __("Apply ({0})", [count]) : __("Apply"));
			};
			this.sheet = new frappe.ui.BottomSheet({
				height: "full",
				header: () => [
					$('<div class="es-bottom-sheet__title"></div>').text(__("Filters")),
					(this.$clear_all = frappe.ui.button({
						label: __("Clear all"),
						variant: "ghost",
						onclick: () => {
							// the open picker saves what it still holds as it goes, so it goes first
							this.drop_picker();
							this.draft.set_filters([]);
							this.panel?.select(this.panel.current, { focus: false });
						},
					})),
				],
				content: () => {
					this.draft = new frappe.ui.FilterChips({
						...this.chip_opts,
						filters: this.next_draft || this.area.filter_chips.filters,
					});
					// what a list script set on a box after load: its options and query
					for (const box of this.area.filter_chips.boxes.values()) {
						const copy = this.draft.box_of(box.df.doctype, box.df.fieldname);
						if (!copy) continue;
						copy.df.options = box.df.options;
						if (box.get_query) copy.get_query = box.get_query;
					}
					this.next_draft = null;
					this.draft.on_render(update);
					update();
					const panel = this.make_panel({
						chips: this.draft,
						advanced: { open: () => this.open_rows_sheet() },
					});
					// a box typed in saves when left; Apply is what leaves it
					$(panel).on("input", ".es-filter-picker__input", (e) => {
						if ($(e.target).closest(".es-filter-picker__search").length) return;
						this.$apply?.prop("disabled", false);
					});
					return panel;
				},
				footer: () => {
					this.$apply = frappe.ui.button({
						label: __("Apply"),
						variant: "solid",
						size: "md",
						onclick: () =>
							this.after_typing(() => {
								this.set_rows(this.draft.filters);
								this.sheet.close("action");
							}),
					});
					update();
					return this.$apply;
				},
				on_open: () => this.close_on_route_change(),
				on_close: () => {
					this.panel?.destroy();
					this.panel = null;
					this.draft?.destroy();
					this.draft = null;
				},
			});
		}
		this.sheet.close("owner");
		this.sheet.open();
	}

	// the rows' sheet starts from the draft, so nothing changes on the list until Apply
	open_rows_sheet() {
		this.after_typing(async () => {
			const filters = this.draft.filters;
			const group = this.area.filter_list;
			this.sheet.close("owner");
			await group.open_sheet({
				on_back: () => this.back_from_rows(),
				// the Classic boxes' filters are rows here: each goes back to its box or a row
				on_apply: this.area.panel_only ? (rows) => this.set_rows(rows) : null,
			});
			// rows of a list script's own toolbar boxes stay: the draft, made from the chips, lacks them;
			// the Classic boxes' filters are in the draft
			const kept = (f) => f.standard_field && !this.area.panel_only;
			group.filters.filter((f) => !kept(f)).forEach((f) => f.remove());
			group.filters = group.filters.filter(kept);
			await group.add_filters(filters);
			if (!group.sheet?.is_open) {
				group.filters.forEach((f) => f.remove());
				group.filters = [];
				await group.add_filters(this.area.filter_chips.filters);
				return;
			}
			group.render_sheet_rows();
		});
	}

	back_from_rows() {
		const group = this.area.filter_list;
		// the rows as they stand in the sheet, not what is applied (get_filters while staged)
		this.next_draft = group.filters
			.filter((f) => (!f.standard_field || this.area.panel_only) && group.is_complete(f))
			.map((f) => f.get_value());
		group.sheet.close("owner");
		this.open_sheet();
	}

	// iOS taps don't always take focus; a typed box saves on blur, a tick later
	after_typing(then) {
		document.activeElement?.blur();
		setTimeout(() => {
			// a box it can't read keeps the sheet open on its message, not the value before it
			const $bad = this.panel?.$wrapper.find('[aria-invalid="true"]');
			if ($bad?.length) return $bad[0].scrollIntoView({ block: "nearest" });
			this.drop_picker();
			then();
		});
	}

	drop_picker() {
		if (!this.panel?.picker) return;
		this.panel.picker.destroy?.();
		this.panel.picker = null;
	}

	toggle_panel() {
		if (this.popover?.is_open) this.popover.close("owner");
		else if (this.sheet?.is_open) this.sheet.close("owner");
		else this.open_panel();
	}

	count_is_estimated() {
		const { count_upper_bound, total_count } = this.list_view;
		return (
			Boolean(count_upper_bound) && (total_count == null || total_count == count_upper_bound)
		);
	}

	// Tab past the panel's last control stops on the Filter button: the × after it clears every filter
	tab_out(e) {
		if (e.key !== "Tab" || e.shiftKey) return;
		const tabbables = [...this.popover.panel.querySelectorAll(TABBABLE)].filter(
			(el) => el.tabIndex >= 0 && el.getClientRects().length
		);
		if (document.activeElement !== tabbables.at(-1)) return;
		e.preventDefault();
		this.popover.close("tab");
	}

	// `once`, as the router's `off` can't unbind
	close_on_route_change() {
		if (this.route_listener) return;
		this.route_listener = true;
		frappe.router.once("change", () => {
			this.route_listener = false;
			this.popover?.close();
			this.area.filter_chips?.close();
		});
	}

	make_panel(opts = {}) {
		const group = this.area.filter_list;
		if (this.area.panel_only) this.copy_box_setup(opts.chips || this.area.filter_chips);
		if (!this.sections)
			this.sections = frappe.ui.FilterPanel.sections_for(this.list_view.doctype);
		this.panel = new frappe.ui.FilterPanel({
			chips: this.area.filter_chips,
			split_by: this.list_view.hidden_chip_fields,
			sections: this.sections,
			...this.view,
			advanced: {
				element: () => {
					group.applied_filters = JSON.stringify(group.get_filters());
					return group.get_popover_content();
				},
				on_hide: () => {
					group.update_filters();
					group.apply_changes();
					this.sync.cancel();
					this.sync_now();
				},
			},
			...opts,
		});
		return this.panel.$wrapper[0];
	}

	// list scripts set options and queries on the Classic boxes; the panel's pickers need them too
	copy_box_setup(chips) {
		const { doctype, page } = this.list_view;
		for (const [fieldname, box] of Object.entries(page?.fields_dict || {})) {
			if (!box?.df) continue;
			const copy = chips.box_of(doctype, fieldname);
			// the Classic ID box is typed, the panel's picks records
			if (!copy || copy.df.fieldtype !== box.df.fieldtype) continue;
			if (box.df.options) copy.df.options = box.df.options;
			if (box.get_query) copy.get_query = box.get_query;
		}
	}
};
