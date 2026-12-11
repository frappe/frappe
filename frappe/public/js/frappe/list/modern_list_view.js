// The Modern List View's grouping controls, loaded with its list (load_modern_list_code).

import { can_have_chip } from "../ui/components/filter_utils.js";
import { focus_soon, search_keys } from "../ui/components/filter_pickers.js";

Object.assign(frappe.views.ListView, {
	/** Select and Link fields (less hidden, masked and virtual ones), Assigned To and Created By. */
	get_groupable_fields(doctype) {
		const meta = frappe.get_meta(doctype);
		// a virtual DocType's list ignores GROUP BY
		if (meta.is_virtual) return [];
		const icons = { Select: "circle-dot", Link: "link-2" };
		const label = (fieldname) => frappe.meta.get_translated_label(doctype, fieldname);
		// a document's series and the one it amends say nothing about it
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
			{ fieldname: "owner", label: label("owner"), icon: "user-round", suggested: true }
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
		// only the totals the editor offers: Sum or Average of a number field
		const totals = Object.fromEntries(
			Object.entries(grouping.totals || {}).filter(
				([field, fn]) =>
					["sum", "avg"].includes(fn) &&
					frappe.model.is_numeric_field(frappe.meta.get_docfield(this.doctype, field))
			)
		);
		return levels.length ? { ...grouping, levels, totals } : null;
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

	/** The DocType's "Show List Layouts as Tabs": its layouts on a row above the quick filters. */
	shows_layout_tabs() {
		return (
			Boolean(this.meta.show_list_layouts_as_tabs) &&
			this.show_saved_layout_menu &&
			frappe.session.user !== "Guest"
		);
	},

	setup_layout_tabs() {
		if (!this.shows_layout_tabs()) return;
		this.$layout_tabs = $('<div class="list-layout-tabs flex items-center"></div>');
		this.$layout_tabs_row = $('<div class="page-form list-layout-tabs-row"></div>')
			.append(this.$layout_tabs)
			.insertBefore(this.page.page_form);
		// phones never show the tabs, also when a window narrows to one
		const phone = window.matchMedia("(max-width: 767.98px)");
		const place = () => {
			this.$layout_tabs_row.toggleClass("hidden", phone.matches);
			(phone.matches ? this.page.page_form : this.$layout_tabs_row).append(
				this.$filter_section
			);
			this.filter_area?.chips?.keep_room?.();
		};
		phone.addEventListener("change", place);
		place();
		// a tablet shows fewer tabs, and fewer still while they don't fit
		this.wide_screen = window.matchMedia("(min-width: 1024px)");
		let width = 0;
		const fit = frappe.utils.debounce(() => this.draw_layout_tabs(), 100);
		new ResizeObserver(([entry]) => {
			if (entry.contentRect.width === width) return;
			width = entry.contentRect.width;
			fit();
		}).observe(this.$layout_tabs[0]);
		this.render_layout_tabs();
	},

	render_layout_tabs() {
		const list_filter = this.list_filter;
		if (!this.$layout_tabs || !list_filter) return;
		const active = String(list_filter.active_layout_name || "default_layout");
		const key = JSON.stringify([
			this.get_tab_layouts().map((l) => [
				l.name,
				list_filter.get_layout_label(l),
				l.for_user,
			]),
			active,
		]);
		// a list refresh with the same tabs leaves them, and an open "more" menu, alone
		if (key === this.layout_tabs_key) return;
		this.layout_tabs_key = key;
		this.draw_layout_tabs();
	},

	max_layout_tabs() {
		return this.wide_screen.matches ? 6 : 3;
	},

	/** Default first, then the layouts; past the room the rest sit in the last tab, "N more". */
	draw_layout_tabs(max = this.max_layout_tabs(), new_in_menu = false) {
		const list_filter = this.list_filter;
		if (!this.$layout_tabs || !list_filter) return;
		const default_tab = { name: "default_layout", label: __("Default") };
		const layouts = [
			default_tab,
			...this.get_tab_layouts().map((layout) => ({
				name: layout.name,
				label: list_filter.get_layout_label(layout),
				personal: Boolean(layout.for_user),
			})),
		];
		const active = String(list_filter.active_layout_name || "default_layout");
		const visible = layouts.slice(0, max);
		const hidden = layouts.slice(max);
		const open_hidden = hidden.find((l) => l.name === active);
		const more = hidden.length && {
			label: open_hidden ? open_hidden.label : __("{0} more", [hidden.length]),
			icon: open_hidden?.personal ? "lock" : null,
		};
		const tabs = [
			...visible.map((l) => ({ label: l.label, icon: l.personal ? "lock" : null })),
			...(more ? [more] : []),
		];
		const active_index = open_hidden
			? visible.length
			: Math.max(
					visible.findIndex((l) => l.name === active),
					0
			  );

		// a redraw replaces every button: the focus, and where an open dialog returns it, move to the new ones
		const in_row = (el) => this.$layout_tabs[0].contains(el);
		const focused =
			in_row(document.activeElement) ||
			(this.more_menu?.is_open && !frappe.ui.open_dialogs.length)
				? document.activeElement
				: null;
		const dialogs = frappe.ui.open_dialogs.filter((d) => in_row(d.modal?.return_to));
		const returns = dialogs.map((d) => d.modal.return_to);
		const old_new = this.layout_new_button;
		const old_trigger = this.more_menu?.trigger_el;
		this.more_menu?.destroy();
		this.more_menu = null;
		this.layout_tabs?.destroy();
		this.layout_tabs = new frappe.ui.Tabs({
			tabs,
			active: active_index,
			panels: false,
			css_class: "list-layout-tabs-bar",
			on_change: (i) => {
				// the "more" tab only opens its menu
				if (more && i === visible.length) {
					this.layout_tabs.set_active(active_index, { silent: true });
					return;
				}
				list_filter.select_layout(visible[i].name, visible[i].label);
			},
		});
		const buttons = this.layout_tabs.tabs.map((entry) => entry.button);
		[...visible, ...(open_hidden ? [open_hidden] : [])].forEach((l, i) => {
			if (l.personal) buttons[i].setAttribute("aria-description", __("Personal"));
		});
		// every layout fits: the tab order and the layouts are still a menu away
		const $manage = more
			? null
			: $('<button type="button" class="es-tabs__tab list-layout-tabs-manage"></button>')
					.text(__("Manage"))
					.append(frappe.utils.icon("chevron-down", "sm"));
		this.more_menu = new frappe.ui.Dropdown({
			trigger: $manage || $(buttons.at(-1)).append(frappe.utils.icon("chevron-down", "sm")),
			align: "start",
			options: () => this.get_more_layouts_menu(hidden, open_hidden, new_in_menu),
		});
		const $new = frappe.ui.button({
			icon: "plus",
			tooltip: __("New layout"),
			variant: "ghost",
			onclick: () => list_filter.open_layout_dialog(),
		});
		this.$layout_tabs.empty().append(this.layout_tabs.$el, $manage, new_in_menu ? null : $new);
		this.layout_new_button = new_in_menu ? null : $new[0];
		const same = (el) =>
			(el === old_new && this.layout_new_button) ||
			(el === old_trigger && this.more_menu.trigger_el) ||
			buttons[active_index];
		dialogs.forEach((d, i) => (d.modal.return_to = same(returns[i])));
		if (focused) same(focused).focus();
		const list = this.layout_tabs.list;
		if (list.scrollWidth <= list.clientWidth) return;
		if (max > 1) this.draw_layout_tabs(max - 1);
		// a narrow tablet: New layout moves into the "more" menu, then Default does too
		else if (more && !new_in_menu) this.draw_layout_tabs(max, true);
		else if (max === 1) this.draw_layout_tabs(0, true);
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

	/** Drag the tabs into order; a System Manager also sets the order everyone starts from. */
	open_tab_order_dialog() {
		const is_admin = frappe.user.has_role("System Manager");
		let scope = is_admin ? "team" : "mine";
		const shown = this.max_layout_tabs() - 1;
		const dialog = new frappe.ui.Dialog({
			title: __("Tab order"),
			primary_action_label: __("Done"),
			primary_action: () => dialog.hide(),
		});
		const $body = $('<div class="list-tab-order flex flex-col gap-3"></div>').appendTo(
			dialog.$body
		);
		const $help = $('<p class="text-p-sm text-ink-gray-5"></p>');
		const $pinned = $('<div class="list-tab-order-row text-ink-gray-5"></div>').append(
			frappe.utils.icon("pin", "sm"),
			$('<span class="flex-1 truncate"></span>').text(__("Default")),
			$('<span class="text-sm"></span>').text(__("Always first"))
		);
		const $list = $('<ol class="list-tab-order-list"></ol>');
		const $reset = frappe.ui.button({
			icon_left: "rotate-ccw",
			label: __("Use the team order"),
			variant: "ghost",
			onclick: () => {
				this.set_layout_order("mine", []);
				draw(layouts()[0]?.name);
			},
		});
		$reset.addClass("self-start");

		const layouts = () => this.get_tab_layouts({ team: scope === "team" });
		const move = (names, name, to) => {
			to = Math.max(0, Math.min(to, names.length - 1));
			if (names[to] === name) return;
			names = names.filter((n) => n !== name);
			names.splice(to, 0, name);
			this.set_layout_order(scope, names);
			draw(name);
		};
		const draw = (focus) => {
			$help.text(
				scope === "team"
					? __(
							"Order of shared layouts for everyone. A person's own order comes first; new layouts go last."
					  )
					: __(
							"Drag to put your tabs in order. Default and the next {0} show as tabs.",
							[shown]
					  )
			);
			const list = layouts();
			const names = list.map((l) => l.name);
			const more = list.length - shown;
			$list.empty();
			if (!list.length) {
				$list.append(
					$('<li class="list-tab-order-row text-ink-gray-5"></li>').text(
						scope === "team" ? __("No shared layouts yet") : __("No layouts yet")
					)
				);
			}
			list.forEach((layout, i) => {
				if (i === shown && more > 0) {
					$list.append(
						$('<li class="list-tab-order-cut" aria-hidden="true"></li>').append(
							$("<span></span>").text(__("Under {0} more", [more]))
						)
					);
				}
				const label = this.list_filter.get_layout_label(layout);
				const $grip = $('<button type="button" class="list-tab-order-grip"></button>')
					.attr({
						"data-name": layout.name,
						"aria-label": __(
							"Move {0}, position {1} of {2}. Use the up and down arrow keys.",
							[label, i + 1, list.length]
						),
					})
					.append(frappe.utils.icon("grip-vertical", "sm"))
					.on("keydown", (e) => {
						const step = { ArrowUp: -1, ArrowDown: 1 }[e.key];
						if (!step) return;
						e.preventDefault();
						move(names, layout.name, i + step);
					});
				$list.append(
					$('<li class="list-tab-order-row sortable"></li>')
						.attr("data-name", layout.name)
						.append(
							$grip,
							$('<span class="flex-1 truncate"></span>').text(label),
							layout.for_user
								? frappe.ui.badge({ label: __("Personal"), icon: "lock" })
								: null
						)
				);
			});
			$reset.toggle(scope === "mine" && this.get_layout_order("mine").length > 0);
			if (focus)
				$list
					.find(`.list-tab-order-grip[data-name="${CSS.escape(focus)}"]`)
					.trigger("focus");
		};

		new Sortable($list[0], {
			handle: ".list-tab-order-grip",
			draggable: ".sortable",
			animation: 150,
			onUpdate: () => {
				const names = $list
					.children(".sortable")
					.map((_, row) => row.dataset.name)
					.get();
				this.set_layout_order(scope, names);
				draw();
			},
		});
		if (is_admin) {
			$body.append(
				frappe.ui.tab_buttons({
					options: [
						{ label: __("For everyone"), value: "team", icon_left: "users" },
						{ label: __("My tabs"), value: "mine", icon_left: "user" },
					],
					value: scope,
					on_change: (value) => {
						scope = value;
						draw();
					},
					type: "underline",
				})
			);
		}
		$body.append($help, $pinned, $list, $reset);
		draw();
		dialog.show();
	},

	get_more_layouts_menu(hidden, open_hidden, new_in_menu) {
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
		if (open_hidden && open_hidden.name !== "default_layout") {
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
		// the dialog opens before the menu closes: focus the trigger first, so closing the dialog returns there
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
					condition: () => new_in_menu,
					onclick: from_menu(() => list_filter.open_layout_dialog()),
				},
				{
					label: __("Reorder tabs"),
					icon: "arrow-up-down",
					onclick: from_menu(() => this.open_tab_order_dialog()),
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

	/** The gear's menu: each row opens its own page in the same popover. */
	make_view_settings_menu(popover) {
		const $panel = $("<div></div>");
		const show = (page) => {
			const pages = {
				group: () => this.make_group_page(popover, show),
				quick: () => this.make_quick_filters_page(show),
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

	/**
	 * The Quick filters page: the DocType's own are fixed, the user adds more for themselves
	 * (the "Customize Quick Filters" dialog's setting). Each change redraws the chips at once.
	 */
	make_quick_filters_page(show) {
		const standard = this.meta.fields
			.filter(
				(df) =>
					(df.fieldname === this.meta.title_field ||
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
		const saved = (frappe.get_user_settings(this.doctype)?.group_by_fields || []).filter(
			(f) => !standard.includes(f)
		);
		// fields that get no chip today (permlevel, deleted) stay saved but are not listed
		const kept = saved.filter((f) => !allowed.has(f));
		let mine = saved.filter((f) => allowed.has(f));

		const $search = $('<input type="text" autocomplete="off">').attr({
			placeholder: __("Search fields"),
			"aria-label": __("Search fields"),
		});
		const $list = $(
			'<div class="list-quick-filters" role="listbox" aria-multiselectable="true"></div>'
		).attr("aria-label", __("Quick filters"));
		const heading = (text) => $('<div class="es-menu__group-label"></div>').text(text);
		const item = (fieldname, picked, locked) =>
			$('<button type="button" class="es-menu__item" role="option"></button>')
				.attr({
					"aria-selected": String(picked),
					"data-state": picked ? "checked" : null,
					"aria-disabled": locked || null,
					"data-fieldname": fieldname,
				})
				.append(
					`<span class="es-combobox__check" aria-hidden="true">${frappe.utils.icon(
						"check",
						"xs"
					)}</span>`,
					$('<span class="es-menu__label"></span>').text(label_of(fieldname)),
					locked ? frappe.utils.icon("lock", "xs", "", "", "es-menu__icon-right") : ""
				)
				.attr("title", locked ? __("Set on the DocType") : null)
				.on("click", (e) => {
					if (locked) return;
					const keyed = !e.detail && keys.lit() === e.currentTarget;
					mine = picked ? mine.filter((f) => f !== fieldname) : [...mine, fieldname];
					draw();
					// the row moved to another section: keep focus on it, so Escape still closes
					const $row = $list.find(`[data-fieldname="${CSS.escape(fieldname)}"]`);
					if (document.activeElement !== $search[0]) $row.trigger("focus");
					else if (keyed) keys.first(rows().indexOf($row[0]) + 1);
					this.set_quick_filter_fields([...mine, ...kept]);
				});
		const draw = () => {
			const q = $search.val().trim().toLowerCase();
			const match = (f) => !q || label_of(f).toLowerCase().includes(q);
			const rest = options
				.map((o) => o.value)
				.filter((f) => !standard.includes(f) && !mine.includes(f));
			const sections = [
				[__("For everyone"), standard.filter(match), true, true],
				[__("Added by you"), mine.filter(match), true, false],
				[__("More fields"), rest.filter(match), false, false],
			];
			$list.empty();
			for (const [title, fields, picked, locked] of sections) {
				if (!fields.length) continue;
				$list.append(
					$('<div class="es-menu__group"></div>').append(
						heading(title),
						fields.map((f) => item(f, picked, locked))
					)
				);
			}
			if (!$list.children().length)
				$list.append($('<div class="es-menu__empty"></div>').text(__("No fields match")));
		};
		const toggleable = ".es-menu__item:not([aria-disabled])";
		const rows = () => [...$list[0].querySelectorAll(toggleable)];
		const keys = search_keys($list[0], toggleable, $search[0]);
		$search.on("input", () => {
			draw();
			keys.reset();
		});
		draw();
		return $("<div></div>").append(
			this.make_view_settings_header(__("Quick filters"), show),
			$('<label class="es-filter-panel__search"></label>').append(
				frappe.utils.icon("search", "sm"),
				$search
			),
			$list
		);
	},

	async set_quick_filter_fields(fields) {
		await frappe.model.user_settings.save(
			this.doctype,
			"group_by_fields",
			fields.length ? fields : null
		);
		const area = this.filter_area;
		this.filters = area.get();
		area.chips?.destroy();
		await area.make_filter_chips();
		area.show_chips();
	},

	make_group_page(popover, show) {
		return $("<div></div>").append(
			this.make_view_settings_header(__("Grouping"), show),
			this.make_group_editor({
				show_header: false,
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
					show_header: false,
					sheet,
					on_change: (grouping) => {
						this.set_grouping(grouping);
						$remove.toggleClass("hidden", !grouping);
					},
				}),
		});
		sheet.open();
	},

	/** A panel the group editor fills once its bundle is in; by default each change applies to the list. */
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
});
