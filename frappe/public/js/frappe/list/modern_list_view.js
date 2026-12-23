import { can_have_chip, touch_phone } from "../ui/components/filter_utils.js";
import {
	focus_soon,
	scroll_cue,
	search_box,
	search_keys,
} from "../ui/components/filter_pickers.js";

// px the row fades at a cut edge (list.scss): the open tab stays clear of it
const TAB_FADE = 32;

Object.assign(frappe.views.ListView, {
	LAYOUT_TABS: 6,

	/** Select and Link fields (less hidden, masked and virtual ones), Assigned To and Created By. */
	get_groupable_fields(doctype) {
		const meta = frappe.get_meta(doctype);
		// a virtual DocType's list ignores GROUP BY
		if (meta.is_virtual) return [];
		const icons = { Select: "circle-dot", Link: "link-2" };
		const label = (fieldname) => frappe.meta.get_translated_label(doctype, fieldname);
		const noise = ["naming_series", "amended_from"];
		const fields = meta.fields
			.filter(
				(df) =>
					icons[df.fieldtype] &&
					!df.hidden &&
					!df.is_virtual &&
					!noise.includes(df.fieldname) &&
					frappe.views.ListView.can_read_field(doctype, df)
			)
			.map((df) => ({
				fieldname: df.fieldname,
				label: label(df.fieldname),
				icon:
					df.fieldtype === "Link" && df.options === "User"
						? "user-round"
						: icons[df.fieldtype],
				has_options: Boolean(frappe.views.ListView.get_option_values(df)),
				// the server sorts a link by its ID, while its group shows the title or full name
				by_id: df.fieldtype === "Link",
				suggested: Boolean(
					df.in_standard_filter || (df.fieldtype === "Select" && df.in_list_view)
				),
			}));
		fields.push(
			{
				fieldname: "_assign",
				label: label("_assign"),
				icon: "users-round",
				suggested: true,
			},
			{
				fieldname: "owner",
				label: label("owner"),
				icon: "user-round",
				by_id: true,
				suggested: true,
			}
		);
		return fields;
	},

	/** The options of a Select field; null for a field with many values or none listed. */
	get_option_values(df) {
		const options =
			df?.fieldtype === "Select" && (df.options || "").split("\n").filter(Boolean);
		return options?.length ? options : null;
	},

	/** Whether the user may see the field's values: its permission level, and not masked. */
	can_read_field(doctype, df) {
		const masked = frappe.get_meta(doctype).masked_fields || [];
		return frappe.perm.has_perm(doctype, df.permlevel) && !masked.includes(df.fieldname);
	},
});

Object.assign(frappe.views.ListView.prototype, {
	/** A saved grouping, less the fields the list can't be grouped by any more; null if none is left. */
	valid_grouping(grouping) {
		if (!grouping?.levels?.length || !frappe.defaults.use_modern_list_view()) return null;
		const fields = frappe.views.ListView.get_groupable_fields(this.doctype);
		const allowed = new Set(fields.map((field) => field.fieldname));
		const levels = Array.isArray(grouping.levels)
			? grouping.levels.filter((level) => allowed.has(level?.fieldname))
			: [];
		const totals = Object.fromEntries(
			Object.entries(grouping.totals || {}).filter(
				([field, fn]) =>
					["sum", "avg"].includes(fn) &&
					frappe.model.is_numeric_field(frappe.meta.get_docfield(this.doctype, field))
			)
		);
		return levels.length ? { ...grouping, levels, totals } : null;
	},

	/** Loads the grouping code before the first grouped refresh; nothing when it isn't needed. */
	load_grouped_rows(refresh_header) {
		if (!this.grouping || this.grouped_rows || this.view_name !== "List") return;
		if (this._grouping_bundle_failed) return;
		return frappe.views.ListView.load_grouping().then(() => {
			// frappe.require resolves on a failed script too: the list then shows ungrouped
			if (frappe.views.ListGroupedRows) {
				this.grouped_rows ??= new frappe.views.ListGroupedRows(this);
			} else {
				this._grouping_bundle_failed = true;
			}
			// the throttled refresh would hand back the one waiting here
			return this.refresh_now(refresh_header);
		});
	},

	setup_group_button() {
		if (!this.has_view_settings_gear()) return;

		this.$group_button = frappe.ui.button({
			icon: "sliders-horizontal",
			tooltip: __("View settings"),
		});
		this.$group_button.append('<span class="list-view-settings-dot hidden"></span>');
		const $selector = $('<div class="list-group-selector flex items-center"></div>').append(
			this.$group_button
		);
		const $filter = this.$filter_section.children(".filter-selector");
		$selector.insertBefore($filter.length ? $filter : this.sort_selector.wrapper);

		const popover = new frappe.ui.Popover({
			trigger: this.$group_button,
			content: () => this.make_view_settings_menu(popover),
			align: "end",
			css_class: "list-view-settings-popover",
		});
		popover.trigger_el.removeEventListener("click", popover.ontriggerclick);
		this.$group_button[0].addEventListener("click", (e) => {
			e.preventDefault();
			frappe.is_mobile() ? this.open_group_sheet() : popover.toggle();
		});
		this.$group_button.one("pointerenter focus", () => frappe.views.ListView.load_grouping());
		this.update_group_button();
		this.setup_layout_tabs();
	},

	shows_layout_tabs() {
		return (
			Boolean(this.meta.show_list_layouts_as_tabs) &&
			this.show_saved_layout_menu &&
			frappe.session.user !== "Guest"
		);
	},

	setup_layout_tabs() {
		if (!this.shows_layout_tabs()) return;
		this.$layout_tabs = $('<div class="list-layout-tabs flex items-start"></div>');
		this.$layout_tabs_row = $('<div class="page-form list-layout-tabs-row"></div>')
			.append(this.$layout_tabs)
			.insertBefore(this.page.page_form);
		// phones never show the tabs, also when a window narrows to one or a phone turns sideways
		const narrow = window.matchMedia("(max-width: 767.98px)");
		const phone_device = touch_phone();
		const place = () => {
			const phone = phone_device || narrow.matches;
			this.$layout_tabs_row.toggleClass("hidden", phone);
			(phone ? this.page.page_form : this.$layout_tabs_row).append(this.$filter_section);
			this.filter_area?.chips?.keep_room?.();
		};
		narrow.addEventListener("change", place);
		place();
		this.render_layout_tabs();
	},

	render_layout_tabs() {
		const list_filter = this.list_filter;
		if (!this.$layout_tabs || !list_filter) return;
		const layouts = [
			{ name: "default_layout", label: __("All") },
			...this.get_tab_layouts().map((layout) => ({
				name: layout.name,
				label: list_filter.get_layout_label(layout),
				personal: Boolean(layout.for_user),
			})),
		];
		const active = String(list_filter.active_layout_name || "default_layout");
		const key = JSON.stringify([layouts, active]);
		// a list refresh with the same tabs leaves them, and an open "more" menu, alone
		if (key === this.layout_tabs_key) return;
		this.layout_tabs_key = key;
		this.draw_layout_tabs(layouts, active);
	},

	/** The first layouts as tabs that scroll sideways; the rest sit in the menu after them. */
	draw_layout_tabs(layouts, active) {
		const { LAYOUT_TABS } = frappe.views.ListView;
		const hidden = layouts.slice(LAYOUT_TABS);
		const open_hidden = hidden.find((l) => l.name === active);
		// a layout opened from the menu shows as the last tab
		const visible = layouts.slice(0, LAYOUT_TABS).concat(open_hidden || []);
		const as_tab = (l) => ({ label: l.label, icon: l.personal ? "lock" : null });
		// each visit to the list makes a new list_filter, and the same tabs stay
		const select = (l) =>
			this.list_filter.select_layout(
				l.name,
				l.name === "default_layout" ? this.list_filter.default_layout_label : l.label
			);
		const active_index = Math.max(
			visible.findIndex((l) => l.name === active),
			0
		);

		// a redraw replaces every button: move focus and dialog return targets to the new ones
		const in_row = (el) => this.$layout_tabs[0].contains(el);
		const focused =
			in_row(document.activeElement) ||
			(this.more_menu?.is_open && !frappe.ui.open_dialogs.length)
				? document.activeElement
				: null;
		const dialogs = frappe.ui.open_dialogs.filter((d) => in_row(d.modal?.return_to));
		const returns = dialogs.map((d) => d.modal.return_to);
		const old_trigger = this.more_menu?.trigger_el;
		this.more_menu?.destroy();
		this.layout_tabs?.destroy();
		this.layout_tabs = new frappe.ui.Tabs({
			tabs: visible.map(as_tab),
			active: active_index,
			panels: false,
			css_class: "list-layout-tabs-bar",
			on_change: (i) => select(visible[i]),
		});
		const buttons = this.layout_tabs.tabs.map((entry) => entry.button);
		// the active tab applies its layout again, as the menus do, after the filters changed
		buttons[active_index].addEventListener("click", () => select(visible[active_index]));
		visible.forEach((l, i) => {
			if (l.personal) buttons[i].setAttribute("aria-description", __("Personal"));
		});
		this.more_menu = new frappe.ui.Dropdown({
			button: { icon: "ellipsis", tooltip: __("Layout options"), variant: "ghost" },
			align: "start",
			options: () => this.get_more_layouts_menu(hidden, open_hidden),
		});
		this.$layout_tabs.empty().append(this.layout_tabs.$el, this.more_menu.$trigger);
		const same = (el) =>
			el === old_trigger ? this.more_menu.trigger_el : buttons[active_index];
		dialogs.forEach((d, i) => (d.modal.return_to = same(returns[i])));
		if (focused) same(focused).focus();
		const list = this.layout_tabs.list;
		const cue = scroll_cue(list);
		// sideways only: scrollIntoView would also scroll the page to the row
		const show_active = () => {
			const tab = buttons[active_index].getBoundingClientRect();
			const room = list.getBoundingClientRect();
			const start = room.left + TAB_FADE;
			const end = room.right - TAB_FADE;
			if (tab.left < start) list.scrollLeft -= start - tab.left;
			else if (tab.right > end) list.scrollLeft += tab.right - end;
		};
		this.layout_tabs_resize?.disconnect();
		this.layout_tabs_resize = new ResizeObserver(() => {
			show_active();
			cue();
		});
		this.layout_tabs_resize.observe(list);
		show_active();
	},

	/**
	 * The user's own order first, then the team's (List View Settings, shared layouts only),
	 * then the app's layouts as it ships them, then the rest newest first.
	 */
	get_tab_layouts({ team = false } = {}) {
		const layouts = (this.list_filter?.filters || []).filter((l) => !team || !l.for_user);
		const by_name = new Map(layouts.map((l) => [l.name, l]));
		const ordered = new Set();
		const take = (name) => by_name.has(name) && ordered.add(by_name.get(name));
		if (!team) this.get_layout_order("mine").forEach(take);
		this.get_layout_order("team").forEach(
			(name) => !by_name.get(name)?.for_user && take(name)
		);
		layouts.filter((l) => l.is_standard).forEach((l) => ordered.add(l));
		[...layouts]
			.sort((a, b) => (b.creation || "").localeCompare(a.creation || ""))
			.forEach((l) => ordered.add(l));
		return [...ordered];
	},

	get_layout_order(scope) {
		const order =
			scope === "team"
				? this.list_view_settings?.layout_order
				: this.my_layout_order ?? frappe.get_user_settings(this.doctype)?.layout_order;
		return [].concat(frappe.utils.parse_json(order) || []);
	},

	set_layout_order(scope, names) {
		if (scope === "team") {
			this.list_view_settings = { ...this.list_view_settings, layout_order: names };
			this.save_team_layout_order(names);
		} else {
			// the saved copy updates when the server answers; the tabs follow at once
			this.my_layout_order = names;
			frappe.model.user_settings.save(
				this.doctype,
				"layout_order",
				names.length ? names : null
			);
		}
		this.render_layout_tabs();
	},

	save_team_layout_order: frappe.utils.debounce(function (names) {
		frappe.xcall("frappe.desk.listview.set_list_settings", {
			doctype: this.doctype,
			values: { layout_order: JSON.stringify(names) },
		});
	}, 300),

	get_more_layouts_menu(hidden, open_hidden) {
		const list_filter = this.list_filter;
		const items = [
			{
				group: __("Layouts"),
				hide_label: true,
				options: hidden.map((l) => ({
					label: l.label,
					icon: l.personal ? "lock" : "layers",
					selected: l === open_hidden,
					onclick: () => list_filter.select_layout(l.name, l.label),
				})),
			},
		];
		if (open_hidden) {
			items.push({
				group: __("Close"),
				hide_label: true,
				options: [
					{
						label: __("Close {0}", [open_hidden.label]),
						icon: "x",
						onclick: () =>
							list_filter.select_layout(
								"default_layout",
								list_filter.default_layout_label
							),
					},
				],
			});
		}
		// the dialog opens before the menu closes: closing it must return to the trigger
		const from_menu = (open) => () => {
			this.more_menu.trigger_el.focus();
			open();
		};
		items.push({
			group: __("Manage"),
			hide_label: true,
			options: [
				{
					label: __("New layout"),
					icon: "plus",
					onclick: from_menu(() => list_filter.open_layout_dialog()),
				},
				{
					label: __("Manage layouts"),
					icon: "settings-2",
					onclick: from_menu(() => list_filter.open_manage_layouts_dialog()),
				},
			],
		});
		return items;
	},

	update_group_button() {
		this.render_layout_tabs();
		if (!this.$group_button) return;
		const label = this.get_grouping_label();
		this.$group_button.find(".list-view-settings-dot").toggleClass("hidden", !label);
		this.$group_button.attr(
			"aria-label",
			label ? __("View settings, grouped by {0}", [label]) : __("View settings")
		);
	},

	make_view_settings_menu(popover) {
		const $panel = $("<div></div>");
		const show = (page, scope) => {
			const pages = {
				group: () => this.make_group_page(popover, show),
				quick: () => this.make_quick_filters_page(show, scope),
			};
			$panel.empty().append(pages[page]?.() || menu());
			$(popover.panel).toggleClass("group-editor-popover", page === "group");
			// the row that was clicked is gone: keep focus in the popover, so Escape still closes it
			if (popover.is_open) {
				$panel.find("button").first().trigger("focus");
				focus_soon($panel.find(".es-filter-panel__search input")[0]);
			}
		};
		const row = ({ icon, label, onclick }) =>
			$('<button type="button" class="es-menu__item"></button>')
				.append(
					frappe.utils.icon(icon, "sm"),
					$('<span class="es-menu__label"></span>').text(label)
				)
				.on("click", onclick);
		const menu = () => {
			const grouping = this.get_grouping_label();
			const $group = row({
				icon: "list-tree",
				label: __("Group"),
				onclick: () => show("group"),
			}).append(
				grouping
					? $('<span class="es-menu__shortcut list-view-settings-value"></span>').text(
							grouping
					  )
					: frappe.utils.icon("chevron-right", "sm", "", "", "es-menu__chevron")
			);
			const $group_row = $('<div class="list-view-settings-group flex items-center"></div>')
				.toggleClass("is-grouped", Boolean(grouping))
				.append($group);
			if (grouping) {
				$group_row.append(
					frappe.ui.button({
						icon: "x",
						variant: "ghost",
						tooltip: __("Remove grouping"),
						onclick: () => {
							this.set_grouping(null);
							show("menu");
						},
					})
				);
			}
			const $quick = row({
				icon: "list-filter",
				label: __("Quick filters"),
				onclick: () => show("quick"),
			}).append(frappe.utils.icon("chevron-right", "sm", "", "", "es-menu__chevron"));
			const $menu = $('<div class="es-menu__group"></div>').append($group_row, $quick);
			if (!frappe.user.has_role("System Manager")) return $menu;
			const settings = this.get_view_settings();
			return $menu.add(
				$('<div class="es-menu__group"></div>').append(
					row({
						icon: "settings",
						label: settings.label,
						onclick: () => {
							popover.close();
							settings.action();
						},
					})
				)
			);
		};
		show("menu");
		return $panel;
	},

	make_view_settings_header(title, show) {
		return $('<div class="list-view-settings-header flex items-center gap-1"></div>').append(
			frappe.ui.button({
				icon: "arrow-left",
				variant: "ghost",
				tooltip: __("Back"),
				onclick: () => show("menu"),
			}),
			$('<span class="text-base-medium text-ink-gray-8"></span>').text(title)
		);
	},

	/** Each user adds quick filters to the DocType's own; a System Manager also picks the DocType's. */
	make_quick_filters_page(show, scope = this.unsaved_quick_filters ? "everyone" : "me") {
		const title_field = this.meta.title_field;
		const fields = this.meta.fields.filter(
			(df) => frappe.model.is_value_type(df.fieldtype) && can_have_chip(this, df)
		);
		const standard = this.meta.fields
			.filter(
				(df) =>
					(df.fieldname === title_field ||
						(df.in_standard_filter && frappe.model.is_value_type(df.fieldtype))) &&
					can_have_chip(this, df)
			)
			.map((df) => df.fieldname);
		const options = this.get_quick_filter_options().filter((o) => {
			const df = frappe.meta.get_docfield(this.doctype, o.value);
			return !df || can_have_chip(this, df);
		});
		const label_of = (fieldname) =>
			options.find((o) => o.value === fieldname)?.label ||
			__(frappe.meta.get_label(this.doctype, fieldname));
		const allowed = new Set(options.map((o) => o.value));
		const saved = frappe.get_user_settings(this.doctype)?.group_by_fields || [];
		const listed = (f) => allowed.has(f) && !standard.includes(f);
		// fields that get no chip (permlevel, deleted) or show for everyone stay saved but are not listed
		const kept = saved.filter((f) => !listed(f));
		let mine = saved.filter(listed);
		let shared = this.unsaved_quick_filters || [...standard];
		let for_everyone = scope === "everyone";
		// a ticked field keeps its place, and the list its scroll, until the page is drawn anew
		let placed;
		const place = () => (placed = for_everyone ? [...shared] : [...mine]);
		place();

		const { $label, $input: $search } = search_box({ placeholder: __("Search fields") });
		const $list = $(
			'<div class="list-quick-filters" role="listbox" aria-multiselectable="true"></div>'
		).attr("aria-label", __("Quick filters"));
		const heading = (text) => $('<div class="es-menu__group-label"></div>').text(text);
		const is_picked = (fieldname) =>
			for_everyone
				? shared.includes(fieldname)
				: standard.includes(fieldname) || mine.includes(fieldname);
		const toggle = (fieldname) => {
			const change = (list) =>
				list.includes(fieldname)
					? list.filter((f) => f !== fieldname)
					: [...list, fieldname];
			if (!for_everyone) {
				mine = change(mine);
				return;
			}
			shared = change(shared);
			// kept until saved: Back, a closed popover or a failed save must not lose them
			this.unsaved_quick_filters = has_changes() ? shared : null;
		};
		const show_picked = ($row, picked) =>
			$row.attr({
				"aria-selected": String(picked),
				"data-state": picked ? "checked" : null,
			});
		const item = (fieldname, fixed) =>
			show_picked(
				$('<button type="button" class="es-menu__item" role="option"></button>'),
				is_picked(fieldname)
			)
				.attr("data-fieldname", fieldname)
				.prop("disabled", fixed)
				.append(
					`<span class="es-combobox__check" aria-hidden="true">${frappe.utils.icon(
						"check",
						"xs"
					)}</span>`,
					$('<span class="es-menu__label"></span>').text(label_of(fieldname))
				)
				.on("click", (e) => {
					toggle(fieldname);
					show_picked($(e.currentTarget), is_picked(fieldname));
					update_save();
					if (!for_everyone) this.set_quick_filter_fields([...mine, ...kept]);
				});
		const get_sections = () => {
			const more = (names, ...shown) => names.filter((f) => !shown.flat().includes(f));
			if (for_everyone) {
				const names = fields.map((df) => df.fieldname);
				return [
					[__("Shown to everyone"), placed, (f) => saving() || f === title_field],
					[__("More fields"), more(names, placed), saving],
				];
			}
			const names = options.map((o) => o.value);
			return [
				[__("For everyone"), standard, () => true],
				[__("Added by you"), placed],
				[__("More fields"), more(names, standard, placed)],
			];
		};
		const draw = () => {
			const q = $search.val().trim().toLowerCase();
			const top = $list.scrollTop();
			$list.empty();
			for (const [title, names, is_fixed] of get_sections()) {
				const matches = names.filter((f) => !q || label_of(f).toLowerCase().includes(q));
				if (!matches.length) continue;
				$list.append(
					$('<div class="es-menu__group"></div>').append(
						heading(title),
						matches.map((f) => item(f, Boolean(is_fixed?.(f))))
					)
				);
			}
			if (!$list.children().length)
				$list.append($('<div class="es-menu__empty"></div>').text(__("No fields match")));
			$list.scrollTop(top);
			update_save();
		};
		const update_save = () =>
			$save.prop("disabled", !has_changes()).attr("aria-busy", saving() ? "true" : null);
		const saving = () => Boolean(this.saving_quick_filters);
		const changes = () => ({
			added: shared.filter((f) => !standard.includes(f)),
			removed: standard.filter((f) => !shared.includes(f)),
		});
		const has_changes = () => Object.values(changes()).some((names) => names.length);
		const $save = frappe.ui.button({
			label: __("Save for everyone"),
			variant: "solid",
			css_class: "w-full",
			onclick: async () => {
				this.saving_quick_filters = true;
				draw();
				try {
					await this.set_standard_quick_filters(changes());
				} finally {
					this.saving_quick_filters = false;
					this.refresh_quick_filters_page();
				}
			},
		});
		const $footer = $('<div class="list-quick-filters-footer"></div>')
			.toggleClass("hidden", !for_everyone)
			.append($save);
		const toggleable = ".es-menu__item:not(:disabled)";
		const keys = search_keys($list[0], toggleable, $search[0]);
		const restart = () => {
			draw();
			$list.scrollTop(0);
			keys.reset();
		};
		$search.on("input", restart);
		draw();
		const can_set_shared =
			frappe.user.has_role("System Manager") &&
			!frappe.model.core_doctypes_list.includes(this.doctype);
		const $scope = can_set_shared
			? $('<div class="list-quick-filters-scope"></div>').append(
					frappe.ui.tab_buttons({
						label: __("Quick filters"),
						options: [
							{ label: __("For me"), value: "me" },
							{ label: __("For everyone"), value: "everyone" },
						],
						value: scope,
						on_change: (value) => {
							for_everyone = value === "everyone";
							$footer.toggleClass("hidden", !for_everyone);
							place();
							restart();
						},
					})
			  )
			: null;
		const $page = $("<div></div>").append(
			this.make_view_settings_header(__("Quick filters"), show),
			$scope,
			$label,
			$list,
			$footer
		);
		// a save can end after the popover closed, went back or opened again
		this.refresh_quick_filters_page = () => {
			if ($page[0].isConnected) show("quick", for_everyone ? "everyone" : "me");
		};
		return $page;
	},

	async set_standard_quick_filters({ added, removed }) {
		try {
			// silent: an error dialog would close the popover
			await frappe.xcall(
				"frappe.desk.doctype.list_view_settings.list_view_settings.update_quick_filters",
				{ doctype: this.doctype, added, removed },
				"POST",
				{ silent: true }
			);
		} catch {
			frappe.ui.toast({
				message: __("Couldn't save the quick filters. Try again."),
				type: "error",
			});
			return;
		}
		this.unsaved_quick_filters = null;
		for (const df of [...this.meta.fields, ...frappe.get_meta(this.doctype).fields]) {
			if (added.includes(df.fieldname)) df.in_standard_filter = 1;
			else if (removed.includes(df.fieldname)) df.in_standard_filter = 0;
		}
		await this.redraw_quick_filters();
		frappe.ui.toast({ message: __("Quick filters saved for everyone"), type: "success" });
	},

	async set_quick_filter_fields(fields) {
		await frappe.model.user_settings.save(
			this.doctype,
			"group_by_fields",
			fields.length ? fields : null
		);
		await this.redraw_quick_filters();
	},

	async redraw_quick_filters() {
		const area = this.filter_area;
		this.filters = area.get();
		// list scripts set queries and options on the boxes in onload; the new boxes need them too
		const setups = Object.entries(this.page.fields_dict).map(([fieldname, box]) => [
			fieldname,
			box?.df?.fieldtype,
			box?.get_query,
			box?.df?.options,
		]);
		area.chips?.destroy();
		await area.make_filter_chips();
		for (const [fieldname, fieldtype, get_query, options] of setups) {
			const box = this.page.fields_dict[fieldname];
			if (box?.df?.fieldtype !== fieldtype) continue;
			if (get_query) box.get_query = get_query;
			if (options) box.df.options = options;
		}
		area.show_chips();
	},

	make_group_page(popover, show) {
		return $("<div></div>").append(
			this.make_view_settings_header(__("Grouping"), show),
			this.make_group_editor({
				on_ready: (editor) => popover.is_open && editor.open_start(),
			}).addClass("list-view-settings-body")
		);
	},

	/** "Status", "Territory › Status" or "Territory + 2 more". */
	get_grouping_label() {
		const labels = (this.grouping?.levels || []).map(({ fieldname }) =>
			frappe.meta.get_translated_label(this.doctype, fieldname)
		);
		if (labels.length > 2) return __("{0} + {1} more", [labels[0], labels.length - 1]);
		if (labels.length === 2) return __("{0} › {1}", labels);
		return labels[0] || "";
	},

	async open_group_sheet() {
		// a second tap while the sheet's bundle loads would open a second sheet
		if (this.opening_group_sheet) return;
		this.opening_group_sheet = true;
		await frappe
			.require(["bottom_sheet.bundle.js", "bottom_sheet.bundle.css"])
			.finally(() => (this.opening_group_sheet = false));
		const $remove = frappe.ui.button({
			label: __("Remove grouping"),
			size: "md",
			css_class: this.grouping ? "" : "hidden",
			onclick: () => {
				this.set_grouping(null);
				sheet.close();
			},
		});
		const sheet = new frappe.ui.BottomSheet({
			title: __("Grouping"),
			// edits apply as they are made: Done only closes
			footer: () => [
				$remove,
				frappe.ui.button({
					label: __("Done"),
					variant: "solid",
					size: "md",
					onclick: () => sheet.close(),
				}),
			],
			content: (sheet) =>
				this.make_group_editor({
					sheet,
					on_change: (grouping) => {
						this.set_grouping(grouping);
						$remove.toggleClass("hidden", !grouping);
					},
				}),
		});
		sheet.open();
	},

	make_group_editor({ on_ready, ...opts } = {}) {
		const $panel = $("<div></div>");
		frappe.views.ListView.load_grouping().then(() => {
			// frappe.require resolves on a failed script too
			if (!frappe.views.ListGroupEditor) return;
			const editor = new frappe.views.ListGroupEditor({
				doctype: this.doctype,
				grouping: this.grouping,
				columns: this.get_field_columns(),
				filters: this.get_filters_for_args(),
				on_change: (grouping) => this.set_grouping(grouping),
				...opts,
			});
			$panel.append(editor.$el);
			on_ready?.(editor);
		});
		return $panel;
	},

	/** After 300 ms over the rows of a new query, so a quick one never flashes. */
	show_loading_rows_soon() {
		if (this.view_name !== "List" || this.loading_more) return;
		clearTimeout(this.loading_rows_timer);
		const shown =
			this.$no_result.is(":visible") ||
			this.$result.children(
				".list-group-section, .list-row-container:not(:first-child, .list-loading-row)"
			).length;
		if (!shown) this.show_loading_rows();
		else if (this.get_query_key() !== this.shown_query) {
			this.loading_rows_timer = setTimeout(() => this.show_loading_rows(), 300);
		}
	},

	/** A layout without the title column has the subject cell first. */
	get_cells_row_html(subject_cell, other_cell, extra = "") {
		const subject_index = Math.max(
			this.columns.findIndex((col) => col.type === "Subject"),
			0
		);
		const cells = this.columns.map((col, i) => {
			const { classes, fieldname } = this.get_header_cell(col);
			return i === subject_index
				? subject_cell(fieldname)
				: other_cell(col, classes, fieldname);
		});
		return this.get_list_row_html_skeleton(
			cells.join("") + extra + this.get_spacer_cells(),
			""
		);
	},

	get_checkbox_room_html() {
		return frappe.ui.skeleton.html({ css_class: "invisible list-checkbox-room" });
	},

	show_loading_rows() {
		this.$result.children(".list-loading-row").remove();
		this.parent.page.main.parent().addClass("list-view");
		// the flag stays for render_list, which must not pin this header's widths
		if (this._refresh_header_on_render) {
			this.render_header(true);
			if (this.grouped) this.grouped_rows.hide_grouped_columns(this.$result);
		} else if (!this.$result.find(".list-row-head").length) {
			this.render_header();
		}
		// the right side's width rule needs one of the classes the first render sets
		if (!this.$result.is(".has-assign-to, .no-assign-to"))
			this.$result.addClass("no-assign-to");
		const $rows = this.grouped
			? this.grouped_rows.loading_rows(3)
			: this.get_loading_rows(Math.max(this.data.length || this.page_length, 3));
		this.$result.find(".list-row-head .list-group-hidden-col").each((_, cell) => {
			$rows
				.find(`[data-fieldname="${cell.dataset.fieldname}"]`)
				.addClass("list-group-hidden-col");
		});
		this.$result.addClass("has-loading-rows").attr("aria-busy", "true").append($rows);
		// the hidden rows kept the list tall and scrolled
		this.$result[0].style.removeProperty("height");
		this.$result.show().parent(".result-container").show().scrollTop(0);
		this.$no_result.hide();
		if (!frappe.is_mobile()) this.apply_column_widths();
		this.sync_right_width();
	},

	hide_loading_rows() {
		clearTimeout(this.loading_rows_timer);
		this.$result
			.removeClass("has-loading-rows")
			.removeAttr("aria-busy")
			.children(".list-loading-row")
			.remove();
	},

	get_loading_rows(count) {
		count = Math.min(count, 20);
		const bar = (width, css_class) =>
			frappe.ui.skeleton.html({ width, height: "14px", css_class });
		const second_line =
			frappe.is_mobile() && this.get_mobile_columns().length
				? `<div class="mobile-layout-line flex min-w-0">
					<div class="mobile-layout mobile-layout-seperator no-seperator">
						<div class="list-row-col py-1.5">${frappe.ui.skeleton.html({
							width: "96px",
							height: "12px",
						})}</div>
					</div>
				</div>`
				: "";
		const rows = Array.from({ length: count }, (_, n) =>
			this.get_cells_row_html(
				(fieldname) =>
					`<div class="list-row-col ellipsis list-subject level" data-fieldname="${fieldname}">
						<span class="level-item select-like">${this.get_checkbox_room_html()}</span>
						<span class="level-item">${bar(["160px", "112px", "136px"][n % 3])}</span>
					</div>`,
				(col, classes, fieldname) => {
					const align = classes.includes("text-right") ? "ms-auto" : "";
					return `<div class="${classes}" data-fieldname="${fieldname}">${bar(
						"50%",
						align
					)}</div>`;
				},
				second_line
			)
		);
		return $(rows.join(""))
			.removeAttr("tabindex")
			.attr("aria-hidden", "true")
			.addClass("list-loading-row");
	},

	/** A scroll page adds only its rows: a phone would repaint the rows on screen. False to draw all. */
	append_rows() {
		const from = this.append_from;
		this.append_from = null;
		const refresh_header = this._refresh_header_on_render || this._pending_initial_header;
		// rows drawn for a phone and for a wider screen don't mix (a turned tablet)
		const same_layout = this.rows_mobile === frappe.is_mobile();
		if (from == null || refresh_header || !same_layout || this.should_use_virtualization())
			return false;
		if (this.grouped) return this.grouped_rows.append_groups();
		const drawn = this.$result
			.find(".list-row-checkbox")
			.map((_, el) => this.get_checkbox_docname($(el)))
			.get();
		const same =
			drawn.length === from && drawn.every((name, i) => name === cstr(this.data[i]?.name));
		if (!same) return false;
		this.$result.append(
			this.data
				.slice(from)
				.map((doc) => this.get_list_row_html(doc))
				.join("")
		);
		const { has_assignto, assign_to_count } = this.get_assignment_stats();
		this.update_listview_classes(has_assignto, assign_to_count);
		return true;
	},

	/** Takes a grouping without refreshing; false when it is the one the list has. */
	use_grouping(grouping) {
		grouping = this.valid_grouping(grouping);
		if (frappe.utils.deep_equal(grouping, this.grouping)) return false;
		const fields = (g) => JSON.stringify(g?.levels.map((level) => level.fieldname));
		const keep_open =
			Boolean(grouping && this.grouping) && fields(grouping) === fields(this.grouping);
		const keep_figures = frappe.utils.deep_equal(grouping?.totals, this.grouping?.totals);
		// reset takes the open groups' rows off the screen
		if (this.grouped && !grouping) this.data = [];
		this.grouping = grouping;
		// a response still on its way was asked for the old grouping
		this.refresh_id = (this.refresh_id || 0) + 1;
		this.grouped_rows?.reset({ keep_open, keep_figures });
		// the groups on screen stay, past the first page too, with no loading rows over them
		this.reset_defaults();
		if (!keep_open) this.page_length = this.selected_page_count;
		if (keep_open && this.grouped) this.shown_query = this.get_query_key();
		this._refresh_header_on_render = true;
		this.update_group_button();
		return true;
	},

	show_load_failed() {
		this.get_count_element().empty();
		this.$result.hide().parent(".result-container").hide();
		this.$paging_area.hide();
		this.$no_result
			.empty()
			.append(
				frappe.ui.empty_state({
					title: __("This list could not be loaded"),
					actions: [
						{
							label: __("Try again"),
							onclick: () => {
								this.last_args = null;
								this.refresh();
							},
						},
					],
				})
			)
			.show();
	},

	set_grouping(grouping) {
		if (!this.use_grouping(grouping)) return Promise.resolve();
		this.last_args = null;
		return this.refresh_now();
	},

	has_view_settings_gear() {
		return (
			this.view_name === "List" &&
			!this.hide_sort_selector &&
			!this.meta.is_virtual &&
			frappe.defaults.use_modern_list_view()
		);
	},
});
