import { safe_href } from "../ui/components/utils.js";

frappe.provide("frappe.views");

frappe.views.BaseList = class BaseList {
	constructor(opts) {
		Object.assign(this, opts);
	}

	show() {
		return frappe.run_serially([
			() => this.show_skeleton(),
			() => this.fetch_meta(),
			() => this.hide_skeleton(),
			() => this.check_permissions(),
			() => this.init(),
			() => this.filter_area?.place_id_filter(),
			() => this.setup_list_filter_by(),
			() => this.before_refresh(),
			() => this.refresh(),
		]);
	}

	init() {
		if (this.init_promise) return this.init_promise;

		let tasks = [
			this.setup_defaults,
			this.set_stats,
			this.setup_fields,
			// make view
			this.setup_page,
			this.setup_main_section,
			this.setup_view,
			this.setup_view_menu,
			this.setup_resize_handler,
		].map((fn) => fn.bind(this));

		this.init_promise = frappe.run_serially(tasks);
		return this.init_promise;
	}

	setup_defaults() {
		this.page_name = frappe.get_route_str();
		this.page_title = this.page_title || frappe.router.doctype_layout || __(this.doctype);
		this.meta = frappe.get_meta(this.doctype);
		this.settings = frappe.listview_settings[this.doctype] || {};
		this.user_settings = frappe.get_user_settings(this.doctype);

		this.start = 0;
		this.page_length = frappe.is_large_screen() ? 100 : 20;
		this.selected_page_count = this.page_length;
		this.data = [];

		this.can_create = frappe.model.can_create(this.doctype);
		this.can_write = frappe.model.can_write(this.doctype);

		this.fields = [];
		this.filters = [];
		this.sort_by = this.meta.sort_field || "creation";
		this.sort_order = (this.meta.sort_order || "desc").toLowerCase();

		// Setup buttons
		this.primary_action = null;
		this.secondary_action = null;

		this.menu_items = [
			{
				label: __("Refresh"),
				action: () => this.refresh(),
				class: "visible-xs",
				// views with a filter row have a Refresh button in it on phones
				condition: () => Boolean(this.hide_filters || this.hide_page_form),
			},
		];
	}

	get_list_view_settings() {
		return frappe
			.call({
				method: "frappe.desk.listview.get_list_settings",
				type: "GET",
				args: {
					doctype: this.doctype,
				},
			})
			.then((doc) => (this.list_view_settings = doc.message || {}));
	}

	async setup_fields() {
		await this.set_fields();
		this.build_fields();
	}

	async set_fields() {
		let fields = [].concat(frappe.model.std_fields_list, this.meta.title_field);

		fields.forEach((f) => this._add_field(f));
	}

	get_fields_in_list_view() {
		return this.meta.fields.filter((df) => {
			return (
				(frappe.model.is_value_type(df.fieldtype) &&
					df.in_list_view &&
					frappe.perm.has_perm(this.doctype, df.permlevel, "read")) ||
				(df.fieldtype === "Currency" && df.options && !df.options.includes(":")) ||
				df.fieldname === "status"
			);
		});
	}

	build_fields() {
		// fill in missing doctype
		this.fields = this.fields.map((f) => {
			if (typeof f === "string") {
				f = [f, this.doctype];
			}
			return f;
		});
		// remove null or undefined values
		this.fields = this.fields.filter(Boolean);
		//de-duplicate
		this.fields = this.fields.uniqBy((f) => f[0] + f[1]);
	}

	_add_field(fieldname, doctype) {
		if (!fieldname) return;

		if (!doctype) doctype = this.doctype;

		if (typeof fieldname === "object") {
			// df is passed
			const df = fieldname;
			fieldname = df.fieldname;
			doctype = df.parent || doctype;
		}

		if (!this.fields) this.fields = [];
		if (!this.is_queryable_field(fieldname, doctype)) {
			return;
		}

		this.fields.push([fieldname, doctype]);
	}

	is_queryable_field(fieldname, doctype) {
		const is_valid_field =
			frappe.model.std_fields_list.includes(fieldname) ||
			frappe.meta.has_field(doctype, fieldname) ||
			fieldname === "_seen";

		const is_virtual = frappe.meta.get_docfield(doctype, fieldname)?.is_virtual;

		return is_valid_field && !is_virtual;
	}

	set_stats() {
		this.stats = ["_user_tags"];
		// add workflow field (as priority)
		this.workflow_state_fieldname = frappe.workflow.get_state_fieldname(this.doctype);
		if (this.workflow_state_fieldname) {
			if (!frappe.workflow.workflows[this.doctype]["override_status"]) {
				this._add_field(this.workflow_state_fieldname);
			}
			this.stats.push(this.workflow_state_fieldname);
		}
	}

	fetch_meta() {
		return frappe.model.with_doctype(this.doctype);
	}

	show_skeleton() {}

	hide_skeleton() {}

	check_permissions() {
		return true;
	}

	setup_page() {
		this.page = this.parent.page;
		this.$page = $(this.parent);
		this.page.main.addClass("layout-main-list");
		this.page.page_form.removeClass("row").addClass("flex");
		this.hide_page_form && this.page.page_form.hide();
		this.setup_page_head();
	}

	setup_page_head() {
		this.set_breadcrumbs();
		this.set_title();
		this.set_menu_items();
	}

	set_title() {
		// the title is the last crumb, which set_breadcrumbs() has already written; this only
		// names the browser tab, so the two cannot disagree about what the page is called
		this.page.title = this.page_title;
		frappe.utils.set_title(this.page_title);
		this.set_deprecated_badge();
	}

	set_deprecated_badge() {
		this.page.$title_area.find(".deprecated-badge").remove();
		if (!this.meta?.deprecated) return;

		frappe.ui
			.badge({
				label: __("Deprecated"),
				theme: "red",
				title: __("This DocType is deprecated and may be removed in a future release"),
				css_class: "deprecated-badge",
			})
			.appendTo(this.page.$title_area);
	}

	setup_view_menu() {
		if (frappe.boot.desk_settings.view_switcher && !this.meta.force_re_route_to_default_view) {
			// one nested dropdown: view rows + the current view's variants
			// (saved layouts, kanban boards, ...) as its submenu
			this.views_list = new frappe.views.ListViewSelect({
				doctype: this.doctype,
				page: this.page,
				list_view: this,
				icon_map: frappe.views.view_icon_map,
				label_map: frappe.views.get_view_label_map(),
			});
		}
	}

	set_default_secondary_action() {
		if (this.secondary_action) {
			const $secondary_action = this.page.set_secondary_action(
				this.secondary_action.label,
				this.secondary_action.action,
				this.secondary_action.icon
			);
			if (!this.secondary_action.icon) {
				$secondary_action.addClass("hidden-xs");
			} else if (!this.secondary_action.label) {
				$secondary_action.addClass("visible-xs");
			}
		} else {
			this.refresh_button = this.page.add_action_icon(
				"refresh-cw",
				() => {
					this.refresh();
				},
				"",
				__("Reload List")
			);
		}
	}

	set_menu_items() {
		this.set_default_secondary_action();

		this.menu_items &&
			this.menu_items.map((item) => {
				if (item.condition && item.condition() === false) {
					return;
				}
				const $item = this.page.add_menu_item(
					item.label,
					item.action,
					item.standard,
					item.shortcut,
					undefined,
					item.group
				);
				if (item.class) {
					$item && $item.addClass(item.class);
				}
			});

		// the DocType's docs, also linked from the list's empty state
		const docs = safe_href(this.meta?.documentation, "list");
		if (docs) {
			this.page.add_dropdown_item({
				label: __("Documentation"),
				click: () => window.open(docs, "_blank"),
				standard: true,
				parent: this.page.menu,
				icon_right: "external-link",
			});
		}
	}

	set_breadcrumbs() {
		this.page.set_breadcrumbs(this.get_breadcrumbs());
	}

	/** The list is the page, so its one crumb is the title and carries no link. */
	get_breadcrumbs() {
		return [{ label: this.page_title, title: __(this.meta?.description) }];
	}

	hide_sidebar() {
		$(document.body).toggleClass("no-list-sidebar", true);
	}

	setup_main_section() {
		return frappe.run_serially(
			[
				this.setup_list_wrapper,
				this.hide_sidebar,
				this.setup_filter_area,
				this.setup_sort_selector,
				this.setup_result_container_area,
				this.setup_result_area,
				this.setup_no_result_area,
				this.setup_freeze_area,
				this.setup_paging_area,
			].map((fn) => fn.bind(this))
		);
	}

	setup_list_wrapper() {
		this.$frappe_list = $('<div class="frappe-list">').appendTo(this.page.main);
	}

	setup_filter_area() {
		if (this.hide_filters) return;
		this.filter_area = frappe.defaults.use_filter_panel()
			? new QuickFilterArea(this)
			: new FilterArea(this);

		// filter chips load their code first; list scripts reach them in onload, after this
		return Promise.resolve(this.filter_area.ready).then(() => {
			if (!this.filters?.length) return;
			return this.filter_area.set(this.filters).catch(() => {
				this.filter_area.clear(false);
			});
		});
	}

	setup_sort_selector() {
		if (this.hide_sort_selector) return;
		this.sort_selector = new frappe.ui.SortSelector({
			parent: this.$filter_section,
			doctype: this.doctype,
			args: {
				sort_by: this.sort_by,
				sort_order: this.sort_order,
			},
			onchange: this.on_sort_change.bind(this),
		});
	}

	on_sort_change() {
		this.refresh();
	}

	/**
	 * Sets up a result container area by appending a new `<div>` element with the class `result-container`
	 * to the `frappe_list` container. This container is used to create a scrollable area for the result content.
	 */
	setup_result_container_area() {
		if (this.view == "List") {
			this.$frappe_list.append($(`<div class="result-container">`));
		}
	}

	setup_result_area() {
		this.$result = $(`<div class="result">`);
		let frappe_list = this.$frappe_list;
		if (this.view == "List") {
			frappe_list = this.$frappe_list.find(".result-container");
		}
		frappe_list.append(this.$result);
	}

	setup_no_result_area() {
		this.$no_result = $(`
			<div class="no-result text-muted flex justify-center align-center">
				${this.get_no_result_message()}
			</div>
		`).hide();
		this.$frappe_list.append(this.$no_result);
	}

	setup_freeze_area() {
		this.$freeze = $('<div class="freeze"></div>').hide();
		this.$frappe_list.append(this.$freeze);
	}

	get_no_result_message() {
		return __("Nothing to show");
	}

	setup_paging_area() {
		const paging_values = [20, 100, 500, 2500];
		this.$paging_area = $(
			`<div class="list-paging-area level">
				<div class="level-left"></div>
				<div class="level-right"></div>
			</div>`
		).hide();
		this.$frappe_list.append(this.$paging_area);

		// the page-size choice is a radio group — TabButtons keeps exactly one
		// pill selected (the old markup hand-rolled this with btn-info +
		// disabled), and the selection survives "Load More" growing the page
		this.paging_button_group = new frappe.ui.TabButtons({
			label: __("Page Size"),
			options: paging_values.map((value) => ({
				label: String(value),
				value: value,
			})),
			value: this.selected_page_count,
			on_change: (value) => {
				this.selected_page_count = value;
				if (this.page_length > value) {
					this.start = 0;
					this.page_length = value;
				} else {
					// growing: fetch only the difference on top of what's loaded
					this.start = this.page_length;
					this.page_length = value - this.page_length;
				}
				this.refresh();
			},
		});
		this.$paging_area.find(".level-left").append(this.paging_button_group.$el);

		this.$paging_area.find(".level-right").append(
			frappe.ui.button({
				label: __("Load More"),
				css_class: "btn-more",
				onclick: () => this.load_more(),
			})
		);
	}

	load_more() {
		this.start = this.get_next_start();
		this.page_length = this.selected_page_count;
		this.refresh();
	}

	/** Where the next page starts; ListView starts after its groups. */
	get_next_start() {
		return this.data.length;
	}

	setup_resize_handler() {
		$(window)
			.off("resize.list-view")
			.on(
				"resize.list-view",
				frappe.utils.debounce(() => {
					if (cur_list?.$result?.is(":visible")) {
						cur_list.set_result_height();
					}
					cur_list?.filter_area?.place_id_filter();
				}, 300)
			);
	}

	set_result_height() {
		if (this.view !== "List") return;
		this.$result[0].style.removeProperty("height");
		// place it at the footer of the page

		let $result_container = this.$result.parent(".result-container");

		// On mobile a fixed height makes the container a second scroller and
		// the page double-scrolls (the browser bar resizing the viewport
		// leaves the pixel height stale). Let rows flow instead — except in
		// virtual mode, which needs a scrollbox to window rows.
		if (frappe.is_mobile() && !this.virtualization_state?.enabled) {
			$result_container.css("height", "");
			return;
		}

		let main_rect = $(".main-section").get(0).getBoundingClientRect();
		let result_top = $result_container.get(0).getBoundingClientRect().top - main_rect.top;
		let resultContainerHeight = Math.floor(
			main_rect.height - this.$paging_area.get(0).getBoundingClientRect().height - result_top
		);
		$result_container.css({
			height: resultContainerHeight + "px",
		});

		this.$result[0].style.height =
			Math.max(this.$result[0].offsetHeight, resultContainerHeight) + "px";
		this.$no_result.css({
			height: window.innerHeight - this.$no_result.get(0).offsetTop + "px",
		});
	}

	get_fields() {
		// convert [fieldname, Doctype] => tabDoctype.fieldname
		return this.fields.map((f) => frappe.model.get_full_column_name(f[0], f[1]));
	}

	get_group_by() {
		let name_field = this.fields && this.fields.find((f) => f[0] == "name");
		if (name_field) {
			return frappe.model.get_full_column_name(name_field[0], name_field[1]);
		}
		return null;
	}

	setup_view() {
		// for child classes
	}

	get_filter_value(fieldname) {
		const filter = this.get_filters_for_args().filter((f) => f[1] == fieldname)[0];
		if (!filter) return;
		if (filter[2] === "like") return filter[3]?.replace(/^%?|%$/g, "");
		else if (filter[2] === "not set") return null;
		else return filter[3];
	}

	get_filters_for_args() {
		// filters might have a fifth param called hidden,
		// we don't want to pass that server side
		return this.filter_area ? this.filter_area.get().map((filter) => filter.slice(0, 4)) : [];
	}

	get_args() {
		let filters = this.get_filters_for_args();
		let group_by = this.get_group_by();
		let group_by_required =
			Array.isArray(filters) &&
			filters.some((filter) => {
				return filter[0] !== this.doctype;
			});
		return {
			doctype: this.doctype,
			fields: this.get_fields(),
			filters,
			order_by: this.sort_selector && this.sort_selector.get_sql_string(),
			start: this.start,
			page_length: this.page_length,
			view: this.view,
			group_by: group_by_required ? group_by : null,
		};
	}

	get_call_args() {
		const args = this.get_args();
		const request = this.method
			? { method: this.method, args }
			: {
					url: `/api/v2/document/${encodeURIComponent(this.doctype)}`,
					api_version: "v2",
					args: this.get_v2_args(args),
			  };
		return {
			...request,
			type: "QUERY",
			freeze: this.freeze_on_refresh || false,
			freeze_message: this.freeze_message || __("Loading") + "...",
		};
	}

	get_v2_args({ doctype, page_length, view, ...args }) {
		return { ...args, limit: page_length, with_user_info: 1 };
	}

	get_rows(r) {
		if (!this.method) return r.data || [];
		const data = r.message || [];
		return Array.isArray(data) ? data : frappe.utils.dict(data.keys, data.values);
	}

	before_refresh() {
		// modify args here just before making the request
		// see list_view.js
	}

	refresh() {
		let args = this.get_call_args();
		if (this.no_change(args)) {
			// console.log('throttled');
			return Promise.resolve();
		}
		this.freeze(true);
		// a newer refresh (a filter change during a scroll load) owns start and page_length
		// now, so an older response must not be rendered over it
		const refresh_id = (this.refresh_id = (this.refresh_id || 0) + 1);
		return frappe.call(args).then((r) => {
			if (refresh_id !== this.refresh_id) return;
			this.prepare_data(r);
			this.toggle_result_area();
			this.before_render();
			this.render();
			this.after_render();
			this.set_result_height();
			this.freeze(false);
			this.reset_defaults();
			if (this.settings.refresh) {
				this.settings.refresh(this);
			}
		});
	}

	no_change(args) {
		// returns true if arguments are same for the last 3 seconds
		// this helps in throttling if called from various sources
		if (this.last_args && JSON.stringify(args) === this.last_args) {
			return true;
		}
		this.last_args = JSON.stringify(args);
		setTimeout(() => {
			this.last_args = null;
		}, 3000);
		return false;
	}

	prepare_data(r) {
		Object.assign(frappe.boot.user_info, this.method ? r.message?.user_info : r.user_info);
		const data = this.get_rows(r);

		if (this.start === 0) {
			this.data = data;
		} else {
			this.data = this.data.concat(data);
		}

		this.data = this.data.uniqBy((d) => d.name);
	}

	reset_defaults() {
		this.page_length = this.page_length + this.start;
		this.start = 0;
	}

	freeze() {
		// show a freeze message while data is loading
	}

	before_render() {}

	after_render() {}

	render() {
		// for child classes
	}

	on_filter_change() {
		// fired when filters are added or removed
	}

	/** What the result area shows and pages through: rows here, groups in a grouped list. */
	get_result_count() {
		return this.data.length;
	}

	toggle_result_area() {
		const count = this.get_result_count();
		this.$result.parent(".result-container").toggle(count > 0);
		this.$result.toggle(count > 0);
		this.$paging_area.toggle(count > 0);
		this.$no_result.toggle(count == 0);

		if (count) {
			const show_more = this.start + this.page_length <= count;
			this.$paging_area.find(".btn-more").toggle(show_more);
		}
	}

	call_for_selected_items(method, args = {}) {
		args.names = this.get_checked_items(true);

		frappe.call({
			method: method,
			args: args,
			freeze: true,
			callback: (r) => {
				if (!r.exc) {
					this.refresh();
				}
			},
		});
	}

	setup_list_filter_by() {
		if (!this.show_saved_layout_menu) {
			return Promise.resolve();
		}

		return new Promise((resolve) => {
			frappe.require("list_filter.bundle.js", () => {
				this.list_filter = new frappe.views.ListFilter(this);
				resolve(this.list_filter.setup_promise);
			});
		});
	}
};

/** Loads the filter chips' code, for a list or a board. */
frappe.views.load_filter_chips = function () {
	// loaded quietly: frappe.require freezes the page while a bundle loads
	return Promise.all(
		["filter_chips.bundle.js", "filter_chips.bundle.css"].map((name) => {
			const path = frappe.assets.bundled_asset(name);
			return frappe.assets.load_asset(path, path);
		})
	);
};

class FilterArea {
	constructor(list_view) {
		this.list_view = list_view;
		this.list_view.page.page_form.append(`<div class="standard-filter-section flex"></div>`);

		const filter_area = this.list_view.hide_page_form
			? this.list_view.page.custom_actions
			: this.list_view.page.page_form;

		this.list_view.$filter_section = $('<div class="filter-section flex">').appendTo(
			filter_area
		);

		this.$filter_list_wrapper = this.list_view.$filter_section;
		this.trigger_refresh = true;

		const refresh = frappe.utils.debounce(this.refresh_list_view.bind(this), 300);
		this.debounced_refresh_list_view = () => {
			// a box filled now goes after the filters added before it, refreshed or not
			this.filter_list?.order_filters(this.get_standard_filters());
			refresh();
		};
		this.setup();
		if (!this.list_view.hide_page_form) this.setup_mobile_toolbar();
	}

	setup_mobile_toolbar() {
		this.list_view.page.page_form.addClass("list-page-form");

		const refresh_button = frappe.ui.button({
			icon: "refresh-cw",
			title: __("Reload List"),
			css_class: "hidden-lg",
			onclick: () => this.list_view.refresh(),
		});
		this.$filter_list_wrapper.find(".filter-selector").prepend(refresh_button);

		this.$mobile_id_filter = $('<div class="mobile-id-filter hidden-lg">').prependTo(
			this.$filter_list_wrapper
		);
	}

	place_id_filter() {
		const id_filter = this.list_view.page.fields_dict.name;
		if (!id_filter || !this.$mobile_id_filter) return;

		// matchMedia keeps placement in sync with the toolbar media queries in list.scss
		const mobile_layout = window.matchMedia("(max-width: 767.98px)").matches;
		const target = mobile_layout ? this.$mobile_id_filter : this.standard_filters_wrapper;
		if (id_filter.wrapper.parentElement === target[0]) return;

		if (mobile_layout) {
			target.append(id_filter.wrapper);
		} else {
			target.prepend(id_filter.wrapper);
		}
	}

	setup() {
		if (!this.list_view.hide_page_form) this.make_standard_filters();
		this.make_filter_list();
		this.user_setting_fields =
			frappe.get_user_settings(this.list_view.doctype)?.group_by_fields || [];

		if (
			!this.list_view.meta.is_virtual &&
			["assigned_to", "owner", "tags"].some((v) => this.user_setting_fields.includes(v))
		) {
			this.render_non_standard_fields_filter();
		}
	}

	get() {
		let filters = this.filter_list.get_filters();
		let standard_filters = this.get_standard_filters();

		const all = filters.concat(standard_filters).uniqBy(JSON.stringify);
		return this.filter_list.order_filters(all, true);
	}

	set(filters) {
		// use to method to set filters without triggering refresh
		this.trigger_refresh = false;
		return this.add(filters, false).then(() => {
			this.trigger_refresh = true;
			this.filter_list.update_filter_button();
		});
	}

	add(filters, refresh = true) {
		if (!filters || (Array.isArray(filters) && filters.length === 0)) return Promise.resolve();

		if (typeof filters[0] === "string") {
			// passed in the format of doctype, field, condition, value
			const filter = Array.from(arguments);
			filters = [filter];
		}

		filters = filters.filter((f) => !this.exists(f));
		// saved filters come in the order they were added
		this.filter_list.order_filters(filters);

		// standard filters = filters visible on list view
		// non-standard filters = filters set by filter button
		const { non_standard_filters, promise } = this.set_standard_filter(filters);

		return promise
			.then(() => {
				return (
					non_standard_filters.length > 0 &&
					this.filter_list.add_filters(non_standard_filters)
				);
			})
			.then(() => {
				refresh && this.list_view.refresh();
			});
	}

	refresh_list_view() {
		// the filter button counts the toolbar boxes too
		this.filter_list.update_filter_button();
		if (this.trigger_refresh) {
			this.list_view.start = 0;
			this.list_view.refresh();
			this.list_view.on_filter_change();
		}
	}

	exists(f) {
		let exists = false;
		// check in standard filters
		const fields_dict = this.get_boxes();
		if (f[2] === "=" && f[1] in fields_dict) {
			const value = fields_dict[f[1]].get_value();
			if (value) {
				exists = true;
			}
		}

		// check in filter area
		if (!exists) {
			exists = this.filter_list.filter_exists(f);
		}

		return exists;
	}

	get_standard_field(fieldname) {
		return this.get_boxes()[fieldname];
	}

	/** The toolbar's filter boxes, by fieldname. */
	get_boxes() {
		return this.list_view.page.fields_dict;
	}

	set_standard_filter(filters) {
		if (filters.length === 0) {
			return {
				non_standard_filters: [],
				promise: Promise.resolve(),
			};
		}

		const fields_dict = this.get_boxes();
		const boxed_fields = new Set();

		return filters.reduce((out, filter) => {
			const [dt, fieldname, condition, value] = filter;
			out.promise = out.promise || Promise.resolve();
			out.non_standard_filters = out.non_standard_filters || [];

			// set in list view area if filters are present
			if (
				!boxed_fields.has(fieldname) &&
				frappe.ui.FilterGroup.fits_box(fields_dict[fieldname], condition, value)
			) {
				boxed_fields.add(fieldname);
				// standard filter
				out.promise = out.promise.then(() => {
					// Set match type for fields that support it
					if (fields_dict[fieldname].df) {
						fields_dict[fieldname].df.match_type = condition;
					}
					// the box adds the wildcards back (get_standard_filters)
					const box_value =
						condition === "like" && typeof value === "string"
							? value.replace(/^%([^%]*)%$/, "$1")
							: value;
					return fields_dict[fieldname].set_value(box_value);
				});
			} else {
				// filter out non standard filters
				out.non_standard_filters.push(filter);
			}
			return out;
		}, {});
	}

	render_non_standard_fields_filter() {
		let get_item_html = (fieldname) => {
			let label, fieldtype;
			if (fieldname === "assigned_to") {
				label = __("Assigned To");
				fieldtype = "Link";
			} else if (fieldname === "owner") {
				label = __("Created By");
				fieldtype = "Link";
			} else if (fieldname === "tags") {
				label = __("Tags");
			}

			return `<div class="group-by-field list-link form-group frappe-control input-max-width">
						<a class="btn btn-default btn-sm flex justify-between list-sidebar-button w-full"
						data-label="${label}" data-fieldname="${fieldname}" data-fieldtype="${fieldtype}"
						href="#" onclick="return false;">
							<span class="ellipsis">${__(label)}</span>
							<span>${frappe.utils.icon("chevrons-up-down", "xs")}</span>
						</a>
			</div>`;
		};

		let filtes_to_add = [];

		if (this.user_setting_fields.includes("owner")) {
			filtes_to_add.push("owner");
		}

		if (this.user_setting_fields.includes("assigned_to")) {
			filtes_to_add.push("assigned_to");
		}

		if (this.user_setting_fields.includes("tags")) {
			filtes_to_add.push("tags");
		}

		let html = filtes_to_add.map(get_item_html).join("");
		this.list_view.page.page_form.find(".standard-filter-section").append(html);
		this.setup_non_standard_items_dropdown();
	}

	setup_non_standard_items_dropdown() {
		let standard_filter_container = this.list_view.page.page_form.find(
			".standard-filter-section"
		);
		standard_filter_container.find(".group-by-field > a").each((i, button) => {
			let $dropdown = $(`<div class="group-by-dropdown"></div>`);
			let popover = new frappe.ui.Popover({
				trigger: button,
				content: () => $dropdown[0],
				on_open: () => this.load_group_by_dropdown($(button), $dropdown),
			});
			$dropdown.on("click", ".group-by-item", (e) => {
				popover.close();
				this.filter_by($(button).data("fieldname"), $(e.currentTarget));
			});
		});
	}

	load_group_by_dropdown($button, $dropdown) {
		this.set_dropdown_loading_state($dropdown);
		let fieldname = $button.attr("data-fieldname");
		let fieldtype = $button.attr("data-fieldtype");

		if (fieldname == "tags") {
			$dropdown.addClass("list-stats-dropdown");
			this.get_stats($dropdown);
			return;
		}
		this.get_group_by_count(fieldname).then((field_count_list) => {
			if (field_count_list.length) {
				if (fieldname == "assigned_to") {
					fieldname = "_assign";
				}
				if (fieldname == "tags") {
					fieldname = "_user_tags";
				}
				let applied_filter = this.list_view.get_filter_value(fieldname);
				this.render_dropdown_items(field_count_list, fieldtype, $dropdown, applied_filter);
				this.setup_search($dropdown);
			} else {
				this.set_empty_state($dropdown);
			}
		});
	}

	filter_by(fieldname, $target) {
		let is_selected = $target.hasClass("selected");
		let value =
			typeof $target.data("value") === "string"
				? decodeURIComponent($target.data("value").trim())
				: $target.data("value");

		if (fieldname == "assigned_to") {
			fieldname = "_assign";
		}
		if (fieldname == "tags") {
			fieldname = "_user_tags";
		}

		return this.list_view.filter_area.remove(fieldname).then(() => {
			if (is_selected) return;
			return this.apply_filter(fieldname, value);
		});
	}

	render_dropdown_items(fields, fieldtype, $dropdown, applied_filter) {
		let standard_html = `
			<div class="dropdown-search mb-1">
				<input type="text"
					placeholder="${__("Search")}"
					data-element="search"
					class="dropdown-search-input form-control input-xs"
				>
			</div>
		`;
		let applied_filter_html = "";
		let dropdown_items_html = "";

		fields.map((field) => {
			if (field.name === applied_filter) {
				applied_filter_html = this.get_dropdown_html(field, fieldtype, true);
			} else {
				dropdown_items_html += this.get_dropdown_html(field, fieldtype);
			}
		});

		let dropdown_html = standard_html + applied_filter_html + dropdown_items_html;
		$dropdown.toggleClass("has-selected", Boolean(applied_filter_html));
		$dropdown.html(dropdown_html);
	}

	get_dropdown_html(field, fieldtype, applied = false) {
		let label;
		if (field.name == null) {
			label = __("Not Set");
		} else if (field.name === frappe.session.user) {
			label = __("Me");
		} else if (fieldtype && fieldtype == "Check") {
			label = field.name == "0" ? __("No") : __("Yes");
		} else if (fieldtype && fieldtype == "Link" && field.title) {
			label = __(field.title);
		} else {
			label = __(field.name);
		}
		let value = field.name == null ? "" : encodeURIComponent(field.name);
		let applied_html = applied
			? `<span class="applied"> ${frappe.utils.icon("check", "xs")} </span>`
			: "";
		return `<div class="group-by-item ${applied ? "selected" : ""}" data-value="${value}">
			<a class="dropdown-item flex justify-between" href="#" onclick="return false;">
				<span class="group-by-value ellipsis" data-name="${field.name}">
					${applied_html}
					${label}
					${
						field.description
							? `<br><span class="small text-muted">${frappe.utils.escape_html(
									field.description
							  )}</span>`
							: ""
					}
				</span>
				<span class="group-by-count">${field.count}</span>
			</a>
		</div>`;
	}

	get_stats($dropdown) {
		let me = this;

		frappe.call({
			method: "frappe.desk.reportview.get_sidebar_stats",
			type: "GET",
			args: {
				stats: ["_user_tags"],
				doctype: me.list_view.doctype,
				// wait for list filter area to be generated before getting filters, or fallback to default filters
				filters:
					(me.list_view.filter_area
						? me.list_view.get_filters_for_args()
						: me.default_filters) || [],
			},
			callback: function (r) {
				let stats = (r.message.stats || {})["_user_tags"] || [];
				me.render_stat(stats, $dropdown);
				frappe.utils.setup_search($dropdown, ".stat-link", ".stat-label");
			},
		});
	}

	render_stat(stats, $dropdown) {
		let args = {
			stats: stats,
			label: __("Tags"),
			applied_filter: this.list_view.get_filter_value("_user_tags"),
		};

		let tag_list = $(frappe.render_template("list_sidebar_stat", args)).on(
			"click",
			".stat-link",
			(e) => {
				let fieldname = $(e.currentTarget).attr("data-field");
				let label = $(e.currentTarget).attr("data-label");
				let condition = "like";
				let existing = this.list_view.filter_area.filter_list.get_filter(fieldname);
				if (existing) {
					existing.remove();
				}
				if (label == "No Tags") {
					label = "not set";
					condition = "is";
				}
				this.list_view.filter_area.add(this.doctype, fieldname, condition, label);
			}
		);

		$dropdown.html(tag_list);
	}

	get_group_by_count(field) {
		let current_filters = this.list_view.get_filters_for_args();

		current_filters = current_filters.filter(
			(f_arr) => !f_arr.includes(field === "assigned_to" ? "_assign" : field)
		);

		let args = {
			doctype: this.list_view.doctype,
			current_filters: current_filters,
			field: field,
		};

		return frappe
			.call({
				method: "frappe.desk.listview.get_group_by_count",
				args: args,
				type: "QUERY",
			})
			.then((r) => {
				let field_counts = r.message || [];
				field_counts = field_counts.filter((f) => f.count !== 0);
				let current_user = field_counts.find((f) => f.name === frappe.session.user);
				field_counts = field_counts.filter(
					(f) => !["Guest", "Administrator", frappe.session.user].includes(f.name)
				);
				// Set frappe.session.user on top of the list
				if (current_user) field_counts.unshift(current_user);
				return field_counts;
			});
	}

	apply_filter(fieldname, value) {
		let operator = "=";
		if (value === "" || (fieldname === "_user_tags" && value === __("No Tags"))) {
			operator = "is";
			value = "not set";
		}
		return this.list_view.filter_area.add(this.list_view.doctype, fieldname, operator, value);
	}

	set_dropdown_loading_state($dropdown) {
		$dropdown.html(`<li>
			<div class="empty-state group-by-loading">
				${__("Loading...")}
			</div>
		</li>`);
	}

	setup_search($dropdown) {
		frappe.utils.setup_search($dropdown, ".group-by-item", ".group-by-value", "data-name");
	}

	set_empty_state($dropdown) {
		$dropdown.html(
			`<div class="empty-state group-by-empty">
				${__("No filters found")}
			</div>`
		);
	}

	remove_filters(filters) {
		filters.map((f) => {
			this.remove(f[1]);
		});
	}

	remove(fieldname) {
		const fields_dict = this.get_boxes();

		if (fieldname in fields_dict) {
			fields_dict[fieldname].set_value("");
		}

		let filter = this.filter_list.get_filter(fieldname);
		if (filter) filter.remove();
		this.filter_list.apply();
		return Promise.resolve();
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
		return frappe.run_serially(promises).then(() => {
			// last, so the filter count drops once, after the toolbar boxes are empty
			this.filter_list.clear_filters();
			this.filter_list.filter_order = [];
			this.trigger_refresh = true;
			if (promises.length === 0) {
				// refresh if there are no standard fields
				this.debounced_refresh_list_view();
			}
		});
	}

	async make_standard_filters() {
		this.standard_filters_wrapper = this.list_view.page.page_form.find(
			".standard-filter-section"
		);
		let fields = [];

		if (!this.list_view.settings.hide_name_filter) {
			let field = {
				fieldtype: "Data",
				label: "ID",
				condition: "like",
				fieldname: "name",
				onchange: () => this.debounced_refresh_list_view(),
			};

			fields.push(field);
		}

		if (
			this.list_view.custom_filter_configs ||
			this.list_view.settings.custom_filter_configs
		) {
			const custom_filter_configs =
				this.list_view.custom_filter_configs ||
				this.list_view.settings.custom_filter_configs;
			await Promise.resolve(
				typeof custom_filter_configs === "function"
					? custom_filter_configs()
					: custom_filter_configs
			).then((configs) => {
				configs.forEach((config) => {
					config.onchange = () => this.debounced_refresh_list_view();
				});

				fields = fields.concat(configs);
			});
		}

		const doctype_fields = this.list_view.meta.fields;
		const title_field = this.list_view.meta.title_field;
		const user_setting_fields =
			frappe.get_user_settings(this.list_view.doctype)?.group_by_fields || [];

		fields = fields.concat(
			doctype_fields
				.filter(
					(df) =>
						(df.fieldname === title_field ||
							((df.in_standard_filter ||
								user_setting_fields.includes(df.fieldname)) &&
								frappe.model.is_value_type(df.fieldtype))) &&
						frappe.perm.has_perm(this.list_view.doctype, df.permlevel)
				)
				.map((df) => {
					let options = df.options;
					let condition = "=";
					let fieldtype = df.fieldtype;
					if (
						[
							"Text",
							"Small Text",
							"Text Editor",
							"HTML Editor",
							"Markdown Editor",
							"Data",
							"Code",
							"Phone",
							"JSON",
							"Read Only",
						].includes(fieldtype)
					) {
						fieldtype = "Data";
						condition = "like";
					}
					if (df.fieldtype == "Select" && df.options) {
						options = df.options.split("\n");
						if (options.length > 0 && options[0] != "") {
							options.unshift("");
							options = options.join("\n");
						}
					}
					if (
						df.fieldtype == "Link" &&
						df.options &&
						frappe.boot.treeviews.includes(df.options)
					) {
						condition = "descendants of (inclusive)";
					}

					return {
						fieldtype: fieldtype,
						label: __(df.label, null, df.parent),
						options: options,
						fieldname: df.fieldname,
						condition: condition,
						onchange: () => this.debounced_refresh_list_view(),
						ignore_link_validation: fieldtype === "Dynamic Link",
						is_filter: 1,
						link_filters: df.link_filters,
					};
				})
		);

		// sort fields to move checkboxes at the end
		fields.sort((a, b) => {
			if (a.fieldtype === "Check" && b.fieldtype !== "Check") {
				return 1;
			} else if (a.fieldtype !== "Check" && b.fieldtype === "Check") {
				return -1;
			} else {
				return 0;
			}
		});

		fields.map((df) => {
			this.list_view.page.add_field(df, this.standard_filters_wrapper);

			const input_fieldtypes = [
				"Data",
				"Text",
				"Small Text",
				"Long Text",
				"Code",
				"Phone",
				"Read Only",
				"Barcode",
			];

			if (input_fieldtypes.includes(df.fieldtype)) {
				const saved_conditions =
					frappe.get_user_settings(this.list_view.doctype, this.list_view.view_name)
						.filter_conditions || {};
				df.match_type = saved_conditions[df.fieldname] || df.condition || "=";
				this.filter_field_with_match_type(df);
			}
		});

		this.place_id_filter();
	}

	filter_field_with_match_type(df) {
		setTimeout(() => {
			const field = this.list_view.page.fields_dict[df.fieldname];
			if (!field || !field.$wrapper) return;

			const $input = field.$wrapper.find("input").first();
			if (!$input.length || $input.closest(".input-group").length) return;

			const getIcon = (match_type) => {
				if (match_type === "=") {
					return frappe.utils.icon("equal");
				} else {
					return frappe.utils.icon("equal-approximately");
				}
			};

			$input.wrap('<div class="input-group"></div>');
			const $inputGroup = $input.parent();

			const $dropdown = $(`
			<div class="input-group-btn mr-0">
				<button type="button" class="btn btn-default  match-type-dropdown-btn">
					${getIcon(df.match_type || "≈")}

				</button>
			</div>
		`);

			$inputGroup.append($dropdown);

			const set_match_type = (new_type) => {
				const current_type = field.df.match_type || "≈";

				if (new_type === current_type) return;

				field.df.match_type = new_type;
				$dropdown.find("button").html(getIcon(new_type));

				const saved_conditions =
					frappe.get_user_settings(this.list_view.doctype, this.list_view.view_name)
						.filter_conditions || {};
				this.list_view.save_view_user_settings?.({
					filter_conditions: { ...saved_conditions, [df.fieldname]: new_type },
				});

				let value = field.get_value?.();
				if (new_type === "=" && value) {
					field.set_value(value.replace(/^%+|%+$/g, ""));
				}

				// Only trigger refresh if field has a value
				if (value) {
					this.debounced_refresh_list_view();
				}
			};

			new frappe.ui.Dropdown({
				trigger: $dropdown.find("button"),
				align: "end",
				options: [
					{ label: __("Equals"), onclick: () => set_match_type("=") },
					{ label: __("Like"), onclick: () => set_match_type("like") },
				],
			});
		}, 100);
	}
	get_standard_filters() {
		const filters = [];
		const fields_dict = this.get_boxes();

		for (let key in fields_dict) {
			let field = fields_dict[key];
			let value = field.get_value();
			if (value) {
				let match_type = field.df.match_type || field.df.condition || "=";
				let condition;

				if (match_type === "like") {
					condition = "like";
					if (typeof value === "string" && !value.includes("%")) {
						value = "%" + value + "%";
					}
				} else if (match_type === "=") {
					condition = "=";
					if (typeof value === "string") {
						value = value.replace(/^%+|%+$/g, "");
					}
				} else {
					// For special conditions like "descendants of (inclusive)"
					condition = field.df.condition || match_type;
				}

				filters.push([
					field.df.doctype || this.list_view.doctype,
					field.df.fieldname,
					condition,
					value,
				]);
			}
		}

		return filters;
	}

	make_filter_list() {
		const { $selector, filter_button, filter_x_button } = frappe.ui.FilterGroup.make_buttons();
		$selector.appendTo(this.$filter_list_wrapper);
		this.filter_button = filter_button;
		this.filter_x_button = filter_x_button;
		this.filter_list = new frappe.ui.FilterGroup({
			base_list: this.list_view,
			toolbar: this,
			parent: this.$filter_list_wrapper,
			doctype: this.list_view.doctype,
			filter_button: this.filter_button,
			filter_x_button: this.filter_x_button,
			default_filters: [],
			on_change: () => this.debounced_refresh_list_view(),
		});
	}

	is_being_edited() {
		// returns true if user is currently editing filters
		return (
			this.filter_list &&
			this.filter_list.wrapper &&
			this.filter_list.wrapper.find(".filter-box:visible").length > 0
		);
	}
}

/** List Filters set to Filter Panel: chips above the list, and the Filter button opens the panel. */
class QuickFilterArea extends FilterArea {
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
		// a chips bundle that fails to load leaves the list, and its Filter button's rows, working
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

	// with chips, a range counts as one filter on the Filter button
	filter_count() {
		if (!this.filter_chips) return null;
		return new Set(this.get().map((f) => `${f[0]}.${f[1]}`)).size;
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
}

// view identity shared by every switcher on a doctype page header — the
// list-family views and the tree view all build their switcher from these
frappe.views.view_icon_map = {
	Image: "image",
	List: "list",
	Report: "sheet",
	Calendar: "calendar",
	Gantt: "square-chart-gantt",
	Kanban: "square-kanban",
	Dashboard: "layout-dashboard",
	Map: "map",
	Tree: "list-tree",
};

frappe.views.get_view_label_map = () => ({
	List: __("List View"),
	Report: __("Report View"),
	Dashboard: __("Dashboard View"),
	Gantt: __("Gantt View"),
	Kanban: __("Kanban View"),
	Calendar: __("Calendar View"),
	Image: __("Image View"),
	Inbox: __("Inbox View"),
	Tree: __("Tree View"),
	Map: __("Map View"),
});

// utility function to validate view modes
frappe.views.view_modes = [
	"List",
	"Report",
	"Dashboard",
	"Gantt",
	"Kanban",
	"Calendar",
	"Image",
	"Inbox",
	"Tree",
	"Map",
];
frappe.views.is_valid = (view_mode) => frappe.views.view_modes.includes(view_mode);
