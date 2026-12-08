import BulkOperations from "./bulk_operations";
import ListSettings from "./list_settings";

const LONG_PRESS_MS = 500;
const LONG_PRESS_SLOP_PX = 10;
// the phone card layout in list.scss
const PHONE_CARD_QUERY = "(max-width: 576px)";

frappe.provide("frappe.views");

frappe.views.ListView = class ListView extends frappe.views.BaseList {
	static load_last_view() {
		const route = frappe.get_route();
		const doctype = route[1];

		if (route.length === 2) {
			const user_settings = frappe.get_user_settings(doctype);
			const last_view = user_settings.last_view;
			frappe.set_route(
				"list",
				frappe.router.doctype_layout || doctype,
				frappe.views.is_valid(last_view) ? last_view.toLowerCase() : "list"
			);
			return true;
		}
		return false;
	}

	constructor(opts) {
		super(opts);
		this.show();
		const meta = frappe.get_meta(this.doctype);
		this.is_large_table = meta?.is_large_table;

		this.debounced_refresh = frappe.utils.debounce(
			this.process_document_refreshes.bind(this),
			this.is_large_table ? 15000 : 2000
		);
		this.count_upper_bound = 1001;
		this._element_factory = new ElementFactory(this.doctype);
		this.column_max_widths = {};
		this.max_number_of_avatars = 3;
		this.max_number_of_fields = 50;
		/*
		 * List view virtualization — kicks in when 2000+ rows are loaded on one page.
		 *
		 * Problem: rendering every row creates thousands of DOM nodes → slow scroll.
		 * Fix: keep all data in this.data, but show only ~30 visible rows + spacer divs.
		 * Spacers (empty divs above/below) keep the scrollbar the correct length.
		 */
		this.virtualization_threshold = 2000; // row count at which we switch to virtual mode
		this.virtualization_row_buffer = 20; // used to extend the window above/below viewport (desktop)
		this.virtualization_row_height = 44; // desktop height guess until we measure a real row
		// Selected row names — needed in virtual mode because off-screen rows are not in the DOM.
		this.checked_docnames = new Set();
		this.virtualization_state = {
			enabled: false, // when true, scroll handler calls render_virtual_rows
			bound: false, // scroll/resize listeners attached to .result-container
			start: -1, // first row index currently in the DOM window
			end: -1, // one past last row index in the DOM window
			raf: null, // pending requestAnimationFrame id — limits scroll to one render per frame
			measured_row_height: null, // real row height from DOM (desktop uses one value for all)
			row_heights: {}, // per-row heights on mobile (card rows differ in size)
			row_height_prefix_sums: [], // prefix sums for mobile spacer/index math
			row_height_prefix_total_rows: 0, // row count used to build cached prefix sums
			last_is_mobile: null, // track desktop ↔ mobile switch
			container: null, // .result-container element we listen to
			scroll_handler: null,
			resize_handler: null,
		};
	}

	has_permissions() {
		return frappe.perm.has_perm(this.doctype, 0, "read");
	}

	show() {
		this.parent.disable_scroll_to_top = true;
		this._shown_layout_name =
			this.list_filter?._initial_layout_restored && this.list_filter.active_layout_name;
		return super.show().then(() => this.notify_pending_attachments());
	}

	notify_pending_attachments() {
		if (!this.meta.enable_upload_first_workflow || this._attachment_notice_dismissed) {
			return;
		}

		return frappe.db
			.count("Attachment Queue", {
				filters: { document_type: this.doctype, created_document: ["is", "not set"] },
			})
			.then((count) => {
				if (this._attachment_notice_dismissed) return;

				// Dropped before the count is checked, so a queue that has been worked
				// through loses the notice the last visit left behind.
				this.page.main.find(".attachment-queue-notice").remove();
				if (!count) return;

				const $notice = frappe.ui.alert({
					icon: "file-text",
					css_class: "attachment-queue-notice mx-4 mt-4",
					title:
						count === 1
							? __("1 uploaded file is waiting for review.")
							: __("{0} uploaded files are waiting for review.", [count]),
					primary_action: {
						label: __("View All"),
						onclick: () => {
							// The dialog ships as its own on-demand bundle (kept out
							// of desk.bundle.js), so load it before opening.
							frappe.require("attachment_queue_review.bundle.js", () => {
								frappe.ui.attachment_queue.show_pending(this.doctype);
							});
						},
					},
					dismissible: true,
					// Only the notice goes away; no queue entry is touched.
					on_dismiss: () => {
						this._attachment_notice_dismissed = true;
					},
				});

				this.page.main.prepend($notice);
			});
	}

	check_permissions() {
		if (!this.has_permissions()) {
			frappe.set_route("");
			frappe.throw(__("Not permitted to view {0}", [this.doctype]));
		}
	}

	show_skeleton() {
		this.$list_skeleton = this.parent.page.container.find(".list-skeleton");
		if (!this.$list_skeleton.length) {
			this.$list_skeleton = $(`
				<div class="row list-skeleton">
					<div class="col-lg-2">
						<div class="list-skeleton-box"></div>
					</div>
					<div class="col">
						<div class="list-skeleton-box"></div>
					</div>
				</div>
			`);
			this.parent.page.container.find(".page-content").append(this.$list_skeleton);
		}
		this.parent.page.container.find(".layout-main").hide();
		this.$list_skeleton.show();
	}

	hide_skeleton() {
		this.$list_skeleton && this.$list_skeleton.hide();
		this.parent.page.container.find(".layout-main").show();
		// the shared scroller still has the last page's place: back to this list's own, or
		// to the top when a link brought new filters
		if (frappe.is_mobile()) {
			const new_filters = !location.search && !$.isEmptyObject(frappe.route_options);
			const same_list = location.search === this.scroll_search && !new_filters;
			frappe.utils.scroll_to(same_list ? this.scroll_top : 0, false, 0, $(".main-section"));
		}
	}

	get view_name() {
		return "List";
	}

	get show_saved_layout_menu() {
		return true;
	}

	get view_user_settings() {
		return this.user_settings[this.view_name] || {};
	}

	setup_defaults() {
		super.setup_defaults();

		this.view = "List";
		// initialize with saved order by
		this.sort_by = this.view_user_settings.sort_by || this.sort_by || "creation";
		this.sort_order = this.view_user_settings.sort_order || this.sort_order || "desc";
		this.grouping = this.valid_grouping(this.view_user_settings.grouping);

		// build menu items
		this.menu_items = this.menu_items.concat(this.get_menu_items());

		// set filters from view_user_settings or list_settings
		if (Array.isArray(this.view_user_settings.filters)) {
			// Priority 1: view_user_settings
			const saved_filters = this.view_user_settings.filters;
			this.filters = this.validate_filters(saved_filters);
		} else {
			// Priority 2: filters in listview_settings
			this.filters = (this.settings.filters || []).map((f) => {
				if (f.length === 3) {
					f = [this.doctype, f[0], f[1], f[2]];
				}
				return f;
			});
		}
		this.patch_refresh_and_load_lib();
		return this.get_list_view_settings().then(() => this.add_recent_filter_on_large_tables());
	}

	add_recent_filter_on_large_tables() {
		if (!this.is_large_table || this.list_view_settings?.disable_automatic_recency_filters) {
			return;
		}
		// Note: versions older than v16 should use "modified" here.
		const recency_field = "creation";

		if (this.filters.length) {
			return;
		}
		this.filters.push([this.doctype, recency_field, "Timespan", "last 90 days"]);
		frappe.show_alert(
			{
				message: __(
					"Automatically applied a filter for recent data. You can disable this behavior from the list view settings."
				),
				indicator: "yellow",
			},
			3
		);
	}

	on_sort_change(sort_by, sort_order) {
		this.sort_by = sort_by;
		this.sort_order = sort_order;
		this.sync_sort_indicators();
		super.on_sort_change();
	}

	validate_filters(filters) {
		let valid_fields = this.meta.fields.map((df) => df.fieldname);
		valid_fields = valid_fields.concat(frappe.model.std_fields_list);
		const table_doctypes = frappe.meta.get_table_fields(this.doctype).map((df) => df.options);
		return filters
			.filter(
				(f) =>
					valid_fields.includes(f[1]) ||
					(table_doctypes.includes(f[0]) && frappe.meta.has_field(f[0], f[1]))
			)
			.uniqBy(JSON.stringify);
	}

	setup_page() {
		this.parent.list_view = this;
		super.setup_page();
	}

	setup_paging_area() {
		super.setup_paging_area();
		// Start loading the virtualization bundle as soon as the user picks a
		// large page size. (The old version of this hook bound to $paging_area
		// from setup_page, which runs BEFORE the paging area exists — the ?.
		// made it a silent no-op, so the preload never actually happened.)
		this.paging_button_group.$el.on("click", () => {
			if (cint(this.paging_button_group.get_value()) >= this.virtualization_threshold) {
				ensure_list_virtualization_loaded().catch(() => {
					this._virtualization_bundle_failed = true;
				});
			}
		});
		this.setup_load_on_scroll();
		this.remember_scroll_position();
	}

	// On a phone the plain list view hides the page-size pills and Load More (see
	// toggle_result_area) and loads the next page as the end of the list nears the screen.
	// Other views built on ListView keep their paging area: Report shows its count there
	// and Gantt its zoom buttons.
	setup_load_on_scroll() {
		if (this.view_name !== "List" || typeof IntersectionObserver === "undefined") return;
		this.load_on_scroll = true;
		// 1px tall: with no height it sits on the scroll box's clip edge, which Safari never
		// reports as visible after the first load
		this.$list_end = $(`<div class="list-end h-px" aria-hidden="true"></div>`);
		this.$result.after(this.$list_end);
	}

	// phones scroll the list, not page through it, and other pages move the shared
	// .main-section while it is away
	remember_scroll_position() {
		if (!this.load_on_scroll || !frappe.is_mobile()) return;
		const main_section = document.querySelector(".main-section");
		main_section?.addEventListener(
			"scroll",
			() => {
				// the route changes before the pages swap, so the swap's jump is not saved
				if (frappe.get_route_str() === this.page_name) {
					this.scroll_top = main_section.scrollTop;
					this.scroll_search = location.search;
				}
			},
			{ passive: true }
		);
	}

	/** The box a phone's list scrolls in: the page's main section. */
	get_mobile_scroll_root() {
		return this.$result.closest(".main-section")[0];
	}

	// measured against the box the rows scroll in: a margin on the screen stops at its edge
	observe_list_end() {
		const root = this.virtualization_state?.enabled
			? this.virtualization_state.container
			: frappe.is_mobile()
			? this.get_mobile_scroll_root()
			: null;
		// a new observer also reports a list end that is already in view; an existing one
		// only reports changes
		this.scroll_observer?.disconnect();
		this.scroll_observer = new IntersectionObserver(
			(entries) => {
				if (entries.some((entry) => entry.isIntersecting)) this.load_more_on_scroll();
			},
			// two screens early: a flick outruns a page that comes over a phone's network
			{ root, rootMargin: "0px 0px 200% 0px" }
		);
		this.scroll_observer.observe(this.$list_end[0]);
	}

	load_more_on_scroll() {
		// a short last page means there is nothing more; this is when Load More hides
		const more = this.grouped
			? this.grouped_rows.has_more
			: this.data.length >= this.page_length;
		// a scroll page started while a refresh is on its way (a realtime update) would drop its response
		if (!frappe.is_mobile() || this.loading_more || this.refreshes_pending || !more) return;
		if (this.get_query_key() !== this.shown_query) return;
		this.loading_more = true;
		this.start = this.get_next_start();
		// a flick covers a 20-row page in a moment: scrolling loads more at a time
		this.page_length = Math.max(this.selected_page_count, 50);
		this.append_from = this.data.length;
		const $loading = (
			this.grouped ? this.grouped_rows.loading_rows(2) : this.get_loading_rows(2)
		).appendTo(this.$result);
		// a newer refresh can render while this one is pending, and then drop its response;
		// its own check of the list end came while this load still held loading_more
		this.refresh_now().finally(() => {
			$loading.remove();
			this.append_from = null;
			this.loading_more = false;
			this.observe_list_end();
		});
	}

	setup_page_head() {
		super.setup_page_head();
		this.set_primary_action();
		this.set_actions_menu_items();
	}

	open_import_dialog() {
		frappe.require("data_import_tools.bundle.js", () => {
			frappe.data_import.open_data_import_dialog({
				reference_doctype: this.doctype,
				import_type: "Insert New Records",
			});
		});
	}

	set_actions_menu_items() {
		this.page.actions_sheet_title = () => {
			const checked = this.get_checked_items();
			if (checked.length !== 1) return __("{0} items selected", [checked.length]);
			const doc = checked[0];
			return frappe.utils.html2text(doc[this.meta.title_field] || "") || doc.name;
		};
		this.actions_menu_items = this.get_actions_menu_items();
		this.workflow_action_menu_items = this.get_workflow_action_menu_items();
		this.workflow_action_items = {};

		const actions = this.actions_menu_items.concat(this.workflow_action_menu_items);
		actions.forEach((item) => {
			const $item = this.page.add_actions_menu_item(
				item.label,
				item.action,
				item.standard,
				null,
				item.icon,
				item.theme
			);
			if (item.class) {
				$item.addClass(item.class);
			}
			if (item.is_workflow_action && $item) {
				// can be used to dynamically show or hide action
				this.workflow_action_items[item.name] = $item;
			}
		});
	}

	show_restricted_list_indicator_if_applicable() {
		const match_rules_list = frappe.perm.get_match_rules(this.doctype);
		if (match_rules_list.length) {
			this.restricted_list = $(
				`<button class="btn btn-xs restricted-button flex align-center">
					${frappe.utils.icon("ban", "xs")}
				</button>`
			)
				.click(() => this.show_restrictions(match_rules_list))
				.appendTo(this.page.page_form.find(".filter-section"));
		}
	}

	show_restrictions(match_rules_list = []) {
		frappe.msgprint(
			frappe.render_template("list_view_permission_restrictions", {
				condition_list: match_rules_list,
			}),
			__("Restrictions", null, "Title of message showing restrictions in list view")
		);
	}

	get_fields() {
		return super
			.get_fields()
			.concat(
				Object.entries(this.link_field_title_fields || {}).map(
					(entry) => entry.join(".") + " as " + entry.join("_")
				)
			);
	}

	async set_fields() {
		this.link_field_title_fields = {};
		let fields = [].concat(
			frappe.model.std_fields_list,
			this.get_fields_in_list_view(),
			[this.meta.title_field, this.meta.image_field],
			this.settings.add_fields || [],
			this.meta.track_seen ? "_seen" : null,
			this.sort_by,
			"enabled",
			"disabled",
			"color"
		);

		await Promise.all(
			fields.map((f) => {
				return new Promise((resolve) => {
					const df =
						typeof f === "string" ? frappe.meta.get_docfield(this.doctype, f) : f;
					if (
						df &&
						df.fieldtype == "Link" &&
						frappe.boot.link_title_doctypes.includes(df.options)
					) {
						frappe.model.with_doctype(df.options, () => {
							const meta = frappe.get_meta(df.options);
							if (meta.show_title_field_in_link && meta.title_field) {
								this.link_field_title_fields[
									typeof f === "string" ? f : f.fieldname
								] = meta.title_field;
							}

							this._add_field(f);
							resolve();
						});
					} else {
						this._add_field(f);
						resolve();
					}
				});
			})
		);

		this.fields.forEach((f) => {
			const df = frappe.meta.get_docfield(f[1], f[0]);
			if (df && df.fieldtype === "Currency" && df.options && !df.options.includes(":")) {
				this._add_field(df.options);
			}
		});
	}

	patch_refresh_and_load_lib() {
		// throttle refresh for 1s
		this.refresh = this.refresh.bind(this);
		// a scroll load skips the throttle: loading_more already keeps it to one at a time,
		// and inside the window the throttle hands back the last refresh's settled promise
		this.refresh_now = this.refresh;
		this.refresh = frappe.utils.throttle(this.refresh, 1000);
		this.load_lib = new Promise((resolve) => {
			if (this.required_libs) {
				frappe.require(this.required_libs, resolve);
			} else {
				resolve();
			}
		});
		// call refresh every 5 minutes
		const interval = 5 * 60 * 1000;
		setInterval(() => {
			// don't call if route is different
			if (frappe.get_route_str() === this.page_name) {
				this.refresh();
			}
		}, interval);
	}

	set_primary_action() {
		if (this.can_create && !frappe.boot.read_only) {
			const doctype_name = __(frappe.router.doctype_layout) || __(this.doctype);
			const add_button_label = __("Add {0}", [doctype_name], "Primary action in list view");
			const primary_action = () => {
				if (this.settings.primary_action) {
					this.settings.primary_action();
				} else {
					this.make_new_doc();
				}
			};
			const options = this.get_create_options();
			const create_button = this.page.set_primary_action(
				// CSS swaps to the short label below the md breakpoint, so the
				// button stays right when the window is resized
				{ label: add_button_label, short_label: __("Add"), options },
				primary_action,
				"plus"
			);
			frappe.ui.keys.add_shortcut({
				shortcut: "ctrl+b",
				action: () => {
					primary_action();
					return true;
				},
				description: __(
					"Create a new document",
					null,
					"Description of a list view shortcut"
				),
				page: this.page,
			});
			this._trim_primary_action_if_overflow(
				create_button,
				add_button_label,
				primary_action,
				options
			);
		} else {
			frappe.ui.keys.off("ctrl+b", this.page);
			this.page.clear_primary_action();
		}
	}

	// If the full label makes the button overflow the header (very long
	// doctype names), re-render it with the short label at every width. Done
	// through set_primary_action, never by writing into the button's DOM, so
	// the icon, responsive spans and shortcut wiring stay coherent.
	_trim_primary_action_if_overflow(btn, add_button_label, primary_action, options) {
		const container = this.page.wrapper.find(".page-head-content")[0];
		if (!container || !btn[0]) return;
		const containerRect = container.getBoundingClientRect();
		const btnRect = btn[0].getBoundingClientRect();
		if (btnRect.right > containerRect.right) {
			const $btn = this.page.set_primary_action(
				{ label: __("Add"), options },
				primary_action,
				"plus"
			);
			const tooltip = $btn.data("es-tooltip");
			if (tooltip) tooltip.set_text(add_button_label);
			else frappe.ui.tooltip($btn, { text: add_button_label, delay: 0 });
		}
	}

	// The other ways this DocType can be created, offered on the Add button's chevron.
	// Without one, the Add button stays a plain button.
	get_create_options() {
		const groups = [];
		if (this.meta.enable_upload_first_workflow) {
			groups.push({
				group: __("Create"),
				hide_label: true,
				options: [
					{
						label: __("Upload"),
						icon: "upload",
						description: __("Create from PDFs or images"),
						onclick: () =>
							frappe.require("upload_first.bundle.js", () =>
								frappe.ui.form.upload_first(this.doctype)
							),
					},
				],
			});
		}

		if (frappe.model.can_import(this.doctype, null, this.meta)) {
			groups.push({
				group: __("Import"),
				hide_label: true,
				options: [
					{
						label: __("Import"),
						icon: "import",
						description: __("Add many from a spreadsheet"),
						onclick: () => this.open_import_dialog(),
					},
				],
			});
		}

		if (groups.length) return groups;
	}

	make_new_doc() {
		const doctype = this.doctype;
		const options = {};
		const allowed_filter_types = [
			"=",
			"descendants of (inclusive)",
			"descendants of",
			"ancestors of",
		];
		this.filter_area.get().forEach((f) => {
			if (allowed_filter_types.includes(f[2]) && frappe.model.is_non_std_field(f[1])) {
				const df = frappe.meta.get_field(doctype, f[1]);
				if (df && !df.read_only) {
					options[f[1]] = f[3];
				}
			}
		});
		frappe.new_doc(doctype, options);
	}

	async setup_view() {
		await this.setup_columns();
		// Header is rendered on first refresh after layout restore in before_refresh().
		if (this.view_name !== "List") this.render_skeleton();
		this.setup_events();
		this.settings.onload && this.settings.onload(this);
		// add_action_item shows Actions; on a list it waits for a selection
		if (!this.checked_docnames.size) this.page.hide_actions_menu();
		this.show_restricted_list_indicator_if_applicable();
	}

	async refresh_columns(meta, list_view_settings) {
		this.meta = meta;
		this.tags_shown = list_view_settings?.show_tags;
		this.list_view_settings = list_view_settings;

		await this.setup_columns();
		this.refresh();
	}

	refresh(refresh_header = false) {
		// a new query (filters, sort, columns) starts from the first page, also over a scroll page
		if (this.shown_query && this.get_query_key() !== this.shown_query) this.start = 0;
		if (
			this.grouping &&
			!this.grouped_rows &&
			this.view_name === "List" &&
			!this._grouping_bundle_failed
		) {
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
		}
		if (refresh_header) {
			this._refresh_header_on_render = true;
		}
		// Load virtualization bundle in parallel with the list fetch (e.g. 2500 page size).
		const load_virtualization =
			this.selected_page_count >= this.virtualization_threshold
				? ensure_list_virtualization_loaded()
				: Promise.resolve();
		let refresh_id;
		this.refreshes_pending = (this.refreshes_pending || 0) + 1;
		return load_virtualization
			.catch(() => {
				this._virtualization_bundle_failed = true;
			})
			.then(() => {
				const request = super.refresh();
				refresh_id = this.refresh_id;
				return request.then(() => {
					// a newer refresh or grouping dropped this response: the newer one finishes the list
					if (refresh_id !== this.refresh_id) return;
					if (refresh_header && !this._header_rendered_in_list) {
						this.render_header(true);
						this.apply_column_widths();
					}
					this._header_rendered_in_list = false;
					this.render_count();
					this.update_checkbox();
					this.update_url_with_filters();
					this.setup_realtime_updates();
					this.apply_styles_basedon_dropdown();
				});
			})
			.catch((error) => {
				if (refresh_id === this.refresh_id && this.view_name === "List") {
					this.hide_loading_rows();
					if (!this.get_result_count()) this.show_load_failed();
				}
				throw error;
			})
			.finally(() => {
				// a list end seen while a refresh was on its way was skipped: look again
				if (!--this.refreshes_pending && this.load_on_scroll) this.observe_list_end();
			});
	}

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
	}

	update_checkbox() {
		if (!this.$checkbox_actions) return;

		this.$checkbox_actions.find(".list-check-all").prop({
			checked: this.data.length > 0 && this.checked_docnames.size === this.data.length,
			indeterminate: this.is_partly_checked(),
		});
	}

	is_partly_checked() {
		return this.checked_docnames.size > 0 && this.checked_docnames.size < this.data.length;
	}

	setup_freeze_area() {
		this.$freeze = $(
			`<div class="freeze flex justify-center align-center text-muted">
				${__("Loading")}...
			</div>`
		).hide();
		this.$result.append(this.$freeze);
	}

	async setup_columns(fields_override = null) {
		// setup columns for list view
		this.columns = [];
		if (
			!fields_override &&
			this.list_filter?.active_layout_name &&
			this.list_filter.active_layout_name !== "default_layout"
		) {
			fields_override = this.list_filter.get_layout_columns(
				this.list_filter.get_active_layout()
			);
		}

		if (fields_override?.length) {
			this.columns = this.build_columns_from_fields(fields_override);
			this.columns = this.columns.slice(0, this.max_number_of_fields);
			this.columns.splice(1, 0, { type: "Tag" });
		} else {
			const get_df = frappe.meta.get_docfield.bind(null, this.doctype);

			// 1st column: title_field or name
			if (this.meta.title_field) {
				this.columns.push({
					type: "Subject",
					df: get_df(this.meta.title_field),
				});
			} else {
				this.columns.push({
					type: "Subject",
					df: {
						label: __("ID"),
						fieldname: "name",
					},
				});
			}

			// 3rd column: Status indicator
			if (frappe.has_indicator(this.doctype)) {
				// indicator
				this.columns.push({
					type: "Status",
				});
			}

			const fields_in_list_view = this.get_fields_in_list_view();
			// Add rest from in_list_view docfields
			this.columns = this.columns.concat(
				fields_in_list_view
					.filter((df) => {
						if (frappe.has_indicator(this.doctype) && df.fieldname === "status") {
							return false;
						}
						if (!df.in_list_view || df.is_virtual) {
							return false;
						}
						return df.fieldname !== this.meta.title_field;
					})
					.map((df) => ({
						type: "Field",
						df,
					}))
			);

			if (this.list_view_settings.fields || (fields_override && fields_override.length)) {
				this.columns = this.reorder_listview_fields(fields_override);
			}

			this.columns = this.columns.slice(0, this.max_number_of_fields);

			// 2nd column: tag - normally hidden doesn't count towards total_fields
			this.columns.splice(1, 0, {
				type: "Tag",
			});

			if (
				!this.settings.hide_name_column &&
				this.meta.title_field &&
				this.meta.title_field !== "name"
			) {
				this.columns.push({
					type: "Field",
					df: {
						label: __("ID"),
						fieldname: "name",
					},
				});
			}
		}

		await this.ensure_column_fields_fetched();
	}

	/**
	 * Ensure every displayed column's field is included in the server fetch set (`this.fields`).
	 * Columns can come from a saved layout or the settings picker and may reference fields that
	 * are not `in_list_view`; without this they render blank because no data is fetched.
	 */
	async ensure_column_fields_fetched() {
		if (!this.columns?.length) return;

		// Snapshot the init-time fetch set once. Restore it on later calls so fields
		// from a previously viewed layout don't stay in the server request forever.
		if (!this._baseline_fields) {
			this._baseline_fields = [...(this.fields || [])];
			this._baseline_link_title_fields = { ...(this.link_field_title_fields || {}) };
		} else {
			this.fields = [...this._baseline_fields];
			this.link_field_title_fields = { ...this._baseline_link_title_fields };
		}

		await Promise.all(
			this.columns.map((col) => {
				const fieldname = col.df?.fieldname;
				if (
					!fieldname ||
					["Tag", "Status"].includes(col.type) ||
					fieldname === "status_field"
				) {
					return null;
				}

				this._add_field(fieldname);

				const df = frappe.meta.get_docfield(this.doctype, fieldname);
				if (!df) return null;

				// Currency columns need their options field (company currency) for formatting.
				if (df.fieldtype === "Currency" && df.options && !df.options.includes(":")) {
					this._add_field(df.options);
				}

				// Link columns that show titles need the linked title field in the fetch set.
				// The linked meta may not be loaded yet, so pull it in before reading title_field.
				if (
					df.fieldtype === "Link" &&
					frappe.boot.link_title_doctypes.includes(df.options)
				) {
					return new Promise((resolve) => {
						frappe.model.with_doctype(df.options, () => {
							const link_meta = frappe.get_meta(df.options);
							if (link_meta?.show_title_field_in_link && link_meta.title_field) {
								if (!this.link_field_title_fields) {
									this.link_field_title_fields = {};
								}
								this.link_field_title_fields[fieldname] = link_meta.title_field;
							}
							resolve();
						});
					});
				}

				return null;
			})
		);

		this.build_fields();
	}

	/** Build list columns directly from saved layout / settings field list (order preserved). */
	build_columns_from_fields(fields) {
		const get_df = frappe.meta.get_docfield.bind(null, this.doctype);
		const subject_fieldname = this.meta.title_field?.trim() || "name";
		const columns = [];

		fields.forEach((field) => {
			if (field.fieldname === "status_field") {
				if (!frappe.has_indicator(this.doctype)) return;
				const col = { type: "Status", df: { fieldname: "status_field" } };
				if (field.width) col.df.width = field.width;
				columns.push(col);
				return;
			}

			let df = get_df(field.fieldname) || {
				label: field.label || field.fieldname,
				fieldname: field.fieldname,
			};
			df = { ...df };
			if (field.width) df.width = field.width;

			const type = field.fieldname === subject_fieldname ? "Subject" : "Field";
			columns.push({ type, df });
		});

		return columns;
	}

	reorder_listview_fields(fields_override = null) {
		let fields_order = [];
		let fields = fields_override;
		if (!fields && this.list_view_settings.fields) {
			fields = JSON.parse(this.list_view_settings.fields);
		}
		if (!fields || !fields.length) return this.columns;

		// title field is fixed — but still honour any saved width from settings
		const subjectCol = this.columns[0];
		const subjectSettings = fields.find((f) => f.fieldname === subjectCol.df?.fieldname);
		if (subjectSettings?.width) {
			subjectCol.df.width = subjectSettings.width;
		}
		fields_order.push(subjectCol);
		this.columns.splice(0, 1);

		for (const field of fields) {
			for (const column of this.columns) {
				if (column.type == "Status" && field.fieldname == "status_field") {
					if (field.width) {
						column.df = column.df || { fieldname: "status_field" };
						column.df.width = field.width;
					}
					fields_order.push(column);
					break;
				} else if (column.type == "Field" && field.fieldname === column.df.fieldname) {
					if (field.width) column.df.width = field.width;
					fields_order.push(column);
					break;
				}
			}
		}

		return fields_order;
	}

	get_no_result_message() {
		let filters = this.filter_area && this.filter_area.get();

		let has_filters_set = filters && filters.length;

		let title = has_filters_set
			? __("No {0} found", [__(this.doctype)])
			: __("No {0} created", [__(this.doctype)]);

		let description = has_filters_set
			? __("Clear the filters to see all records.")
			: this.meta.description
			? __(this.meta.description)
			: this.can_create
			? __("Create your first {0} to get started.", [__(this.doctype)])
			: __("Nothing has been added yet.");

		const actions = [];
		if (this.can_create) {
			actions.push({
				label: __("Create"),
				icon: "plus",
				css_class: "btn-new-doc",
			});

			// importing doesn't depend on the filters; some lists open with one already set
			if (frappe.model.can_import(this.doctype, null, this.meta)) {
				actions.push({
					label: __("Import"),
					icon: "import",
					css_class: "btn-import-doc",
				});
			}
		}

		if (this.meta.documentation) {
			actions.push({
				label: __("Documentation"),
				href: this.meta.documentation,
				icon: "external-link",
				variant: "outline",
			});
		}

		let icon = "file";
		if (this.meta.icon && !this.meta.icon.startsWith("fa fa-")) {
			icon = this.meta.icon;
		}

		return frappe.ui.empty_state.html({
			icon,
			title,
			description,
			actions,
		});
	}

	freeze(loading) {
		if (loading) this.show_loading_rows_soon();
		if (this.list_view_settings && !this.list_view_settings.disable_count) {
			this.get_count_element().html(
				`<span>${__("Refreshing", null, "Document count in list view")}...</span>`
			);
		}
	}

	get_call_args() {
		return this.grouped ? this.grouped_rows.get_call_args() : super.get_call_args();
	}

	prepare_data(r) {
		if (this.grouped) this.grouped_rows.prepare_data(r);
		else super.prepare_data(r);
	}

	get_args() {
		const args = super.get_args();

		if (this.list_view_settings && !this.list_view_settings.disable_comment_count) {
			args.with_comment_count = 1;
		} else {
			args.with_comment_count = 0;
		}

		return args;
	}

	before_refresh() {
		let route_promise = Promise.resolve();
		let has_route_filters = false;

		if (frappe.route_options && this.filter_area) {
			if (frappe.route_options.reset_filters) {
				frappe.route_options = null;
				this._shown_layout_name = null;
				const url = new URL(window.location.href);
				url.searchParams.delete("reset_filters");
				history.replaceState(history.state, "", url.toString());
				this._set_breadcrumb_layout(null);
				route_promise = this.filter_area.clear();
			} else {
				const layout_name = frappe.route_options._layout || null;
				this._set_breadcrumb_layout(layout_name);

				this.filters = this.parse_filters_from_route_options();
				frappe.route_options = null;

				if (this.filters.length > 0) {
					has_route_filters = true;
					route_promise = this.filter_area
						.clear(false)
						.then(() => this.filter_area.set(this.filters));
				}
			}
		}

		return route_promise
			.then(() => {
				if (this.list_filter && !this.list_filter._initial_layout_restored) {
					return this.list_filter.restore_layout_from_route_signature({
						refresh: false,
						has_route_filters,
						shown_name: this._shown_layout_name,
					});
				}
			})
			.then(() => {
				// First paint: rebuild header once columns/filters are resolved (avoids default→layout shift).
				this._pending_initial_header = true;
			});
	}

	get_breadcrumbs() {
		if (!this.breadcrumb_layout) return super.get_breadcrumbs();

		const layout = (frappe.boot.doctype_layouts || []).find(
			(l) => l.name === this.breadcrumb_layout
		);
		return [
			{
				label: __(this.doctype),
				// the layout filters this list, so going back up has to drop those filters
				href: `/desk/${frappe.router.slug(this.doctype)}?reset_filters=1`,
			},
			{ label: __(layout?.title || this.breadcrumb_layout) },
		];
	}

	_set_breadcrumb_layout(layout_name) {
		if ((this.breadcrumb_layout || null) === layout_name) return;
		this.breadcrumb_layout = layout_name;
		this.set_breadcrumbs();
	}

	parse_filters_from_settings() {
		return (this.settings.filters || []).map((f) => {
			if (f.length === 3) {
				f = [this.doctype, f[0], f[1], f[2]];
			}
			return f;
		});
	}

	get_next_start() {
		return this.grouped ? this.grouped_rows.next_start : super.get_next_start();
	}

	toggle_result_area() {
		super.toggle_result_area();
		if (this.grouped) this.$paging_area.find(".btn-more").toggle(this.grouped_rows.has_more);
		this.toggle_actions_menu_button(this.checked_docnames.size > 0);
		// scroll loading replaces the paging area on a phone (setup_load_on_scroll)
		if (this.load_on_scroll && frappe.is_mobile()) this.$paging_area.hide();
	}

	toggle_actions_menu_button(toggle) {
		if (toggle) {
			this.page.show_actions_menu();
			this.page.clear_primary_action();
		} else {
			this.page.hide_actions_menu();
			this.set_primary_action();
		}
	}

	render_header(refresh_header = false) {
		if (refresh_header) {
			this.$result.find(".list-row-head").remove();
		}
		if (this.$result.find(".list-row-head").length === 0) {
			// append header once
			this.$result.prepend(this.get_header_html());
			// list.scss styles a grouped result by this class
			this.$result
				.toggleClass("is-grouped", this.grouped)
				.parent(".result-container")
				.toggleClass("is-grouped", this.grouped);

			if (this.filter_area.filter_list.get_filter_value("_liked_by")) {
				// if there is a liked fitler, then add liked
				this.$result.find(".list-liked-by-me").addClass("liked");
			}
		}
		this.sync_sort_indicators();
		this.setup_column_resize();
	}

	render_skeleton() {
		const $row = this.get_list_row_html_skeleton(
			'<div><input type="checkbox" class="render-list-checkbox"/></div>'
		);
		this.$result.append($row);
	}

	/** At once when nothing is shown; after 300 ms over the rows of a new query, so a quick one never flashes. */
	show_loading_rows_soon() {
		// a scroll page keeps the query: no loading rows, and no layout read to decide it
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
	}

	/**
	 * A row of the list's columns: `subject_cell(fieldname)` in the title's, `other_cell(col, classes, fieldname)`
	 * in the rest; a layout without the title column has the subject cell first.
	 */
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
	}

	/** An invisible box where a row's checkbox sits, so a row without one lines up. */
	get_checkbox_room_html() {
		return frappe.ui.skeleton.html({ css_class: "invisible list-checkbox-room" });
	}

	get_field_columns() {
		return this.columns.filter((col) => col.type === "Field").map((col) => col.df);
	}

	/** The query without its paging: one key for every page of it. */
	get_query_key(args = this.get_call_args().args) {
		const { start, page_length, limit, ...query } = args;
		return JSON.stringify(query);
	}

	show_loading_rows() {
		this.$result.children(".list-loading-row").remove();
		this.parent.page.main.parent().addClass("list-view");
		if (!this.$result.find(".list-row-head").length) this.render_header();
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
		// the rows they hide kept the list tall and scrolled: the loading rows show at the top
		this.$result[0].style.removeProperty("height");
		this.$result.show().parent(".result-container").show().scrollTop(0);
		this.$no_result.hide();
		if (!frappe.is_mobile()) this.apply_column_widths();
		this.sync_right_width();
	}

	hide_loading_rows() {
		clearTimeout(this.loading_rows_timer);
		this.$result
			.removeClass("has-loading-rows")
			.removeAttr("aria-busy")
			.children(".list-loading-row")
			.remove();
	}

	/** Up to a screen of loading rows shaped like this list's rows. */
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
	}

	setup_column_resize() {
		if (frappe.is_mobile()) return;

		// Clean up any previous listeners to avoid duplicates on re-render
		this.$result.off("mousedown.list-col-resize");
		$(document).off("mousemove.list-col-resize mouseup.list-col-resize");

		let isDragging = false;
		let fieldname = null;
		let startX = 0;
		let startWidth = 0;
		// In RTL the handle sits on the inline-end (left) edge, so dragging
		// left grows the column — the mouse delta must be inverted.
		const dir = frappe.utils.is_rtl() ? -1 : 1;

		this.$result.on(
			"mousedown.list-col-resize",
			".list-row-head .list-col-resize-handle",
			(e) => {
				e.preventDefault();
				if (this.list_view_settings?.disable_scrolling) {
					frappe.show_alert({
						message: __(
							"Column width cannot be saved because Disable Scrolling is enabled in List Settings"
						),
						indicator: "orange",
					});
					return;
				}
				const $col = $(e.target).closest(".list-row-col");
				fieldname = $col.attr("data-fieldname");
				if (!fieldname || fieldname === "undefined") return;

				isDragging = true;
				startX = e.pageX;
				startWidth = $col.outerWidth();
				$("body").addClass("list-col-resizing");
			}
		);

		$(document).on("mousemove.list-col-resize", (e) => {
			if (!isDragging || !fieldname) return;
			const newWidth = Math.max(50, Math.min(400, startWidth + dir * (e.pageX - startX)));
			this.$result.find(`.list-row-col[data-fieldname="${fieldname}"]`).css({
				width: newWidth,
				flex: `0 0 ${newWidth}px`,
			});
		});

		$(document).on("mouseup.list-col-resize", (e) => {
			if (!isDragging) return;
			isDragging = false;
			$("body").removeClass("list-col-resizing");

			if (fieldname) {
				const newWidth = Math.max(
					50,
					Math.min(400, startWidth + dir * (e.pageX - startX))
				);
				this.column_max_widths[fieldname] = newWidth;
				this.save_column_width(fieldname, newWidth);
				this.toggle_right_border();
				// a group label runs up to the first total: the column it measured moved
				if (this.grouped) this.grouped_rows.fit_labels();
			}
			fieldname = null;
		});
	}

	save_column_width(fieldname, width) {
		if (
			this.list_filter?.active_layout_name &&
			this.list_filter.active_layout_name !== "default_layout"
		) {
			const layout = this.list_filter.get_active_layout();
			if (!layout || !this.list_filter.can_edit_layout(layout)) return;
			const columns = this.list_filter.get_current_columns_state();
			const column = columns.find((row) => row.fieldname === fieldname);
			if (column) column.width = width;
			this.list_filter.update_layout_columns(layout, columns);
			return;
		}

		let fields;

		if (this.list_view_settings?.fields) {
			fields = JSON.parse(this.list_view_settings.fields);
		} else {
			// No saved field order yet — build it from current columns
			fields = this.columns
				.filter((col) => col.type !== "Tag")
				.map((col) => {
					if (col.type === "Status") {
						return { fieldname: "status_field", label: __("Status") };
					}
					return { fieldname: col.df?.fieldname, label: col.df?.label || "" };
				})
				.filter((f) => f.fieldname);
		}

		const field = fields.find((f) => f.fieldname === fieldname);
		if (field) {
			field.width = width;
		}

		frappe.call({
			method: "frappe.desk.doctype.list_view_settings.list_view_settings.save_listview_settings",
			args: {
				doctype: this.doctype,
				listview_settings: {
					...(this.list_view_settings || {}),
					fields: JSON.stringify(fields),
				},
				removed_listview_fields: [],
			},
			callback: (r) => {
				this.list_view_settings = r.message.listview_settings;
			},
		});
	}

	before_render() {
		this.settings.before_render && this.settings.before_render();
		frappe.model.user_settings.save(this.doctype, "last_view", this.view_name);
		if (this.list_filter?._applying_layout) {
			return;
		}
		// Layout restore runs in before_refresh; only persist default-layout state here.
		if (this.list_filter && !this.list_filter._initial_layout_restored) {
			return;
		}
		if (
			!this.list_filter?.active_layout_name ||
			this.list_filter.active_layout_name === "default_layout"
		) {
			const saved = frappe.get_user_settings(this.doctype, this.view_name);
			this.save_view_user_settings({
				filters: this.filter_area && this.filter_area.get(),
				sort_by: this.sort_selector && this.sort_selector.sort_by,
				sort_order: this.sort_selector && this.sort_selector.sort_order,
				...(this.grouping || saved.grouping ? { grouping: this.grouping } : {}),
			});
		}
	}

	after_render() {
		this.$no_result.html(this.get_no_result_message());
		this.setup_new_doc_event();
		// after every render, not only a scroll load: a first page or a filtered page that
		// fits on screen leaves the list end in view, and nothing else would report it
		if (this.load_on_scroll) this.observe_list_end();
		this.paint_tag_colors();
	}

	// The rows do not wait for the colours: pills show the hashed colour, then the stored one.
	paint_tag_colors() {
		const $pills = this.$result.find(".tag-pill");
		if (!$pills.length) return;
		frappe.tags.load_colors().then(() => {
			$pills.each((_, pill) => {
				const style = frappe.tags.color_style(pill.title);
				if (style) pill.setAttribute("style", style);
			});
		});
	}

	render() {
		this.hide_loading_rows();
		if (this.view_name === "List") this.shown_query = this.get_query_key();
		if (!this.append_rows()) this.render_list();
		this.set_rows_as_checked();
	}

	render_list() {
		// Don't tear down rows until the lazy-loaded bundle is ready — avoids an empty flash.
		if (
			this.should_use_virtualization() &&
			!frappe.views.ListView.prototype.render_virtual_rows
		) {
			ensure_list_virtualization_loaded()
				.then(() => this.render_list())
				.catch(() => {
					// Bundle missing or failed — render all rows instead of retrying forever.
					this._virtualization_bundle_failed = true;
					if (!this._virtualization_bundle_failure_notified) {
						this._virtualization_bundle_failure_notified = true;
						frappe.show_alert(
							{
								message: __(
									"List virtualization failed to load. Rendering full list."
								),
								indicator: "orange",
							},
							5
						);
					}
					this.render_list();
				});
			return;
		}

		this.prune_checked_docnames();
		const refresh_header = this._refresh_header_on_render || this._pending_initial_header;
		if (!refresh_header) {
			this.capture_column_widths_from_dom();
		}

		const place = this.grouped && this.grouped_rows.remember_place();
		this.$result.find(".list-row-container:not(.list-loading-row)").remove();
		this.$result.find(".list-virtual-spacer").remove();
		this.parent.page.main.parent().addClass("list-view");
		this.render_header(refresh_header);
		if (refresh_header) {
			this._header_rendered_in_list = true;
			this._refresh_header_on_render = false;
			this._pending_initial_header = false;
		}

		const { has_assignto, assign_to_count } = this.get_assignment_stats();

		if (this.grouped) {
			this.teardown_virtualization_scroll_handler?.();
			this.grouped_rows.render();
			this.grouped_rows.restore_place(place);
		} else if (this.should_use_virtualization()) {
			this.sync_virtualization_viewport_mode();
			this.setup_virtualization_scroll_handler();
			// restore the fixed container height (mobile drops it for small
			// lists) BEFORE the first window render — otherwise the window
			// math reads the container's own content as the viewport
			this.set_result_height();
			this.render_virtual_rows(true);
		} else {
			// Small list path: original behaviour — render every row into the DOM.
			if (frappe.views.ListView.prototype.teardown_virtualization_scroll_handler) {
				this.teardown_virtualization_scroll_handler();
			}
			if (this.data.length > 0) {
				// build all rows, insert once — per-row appends turn any
				// geometry read in the loop into a re-layout of the growing
				// list (quadratic on big pages)
				const rows_html = this.data.map((doc) => this.get_list_row_html(doc)).join("");
				this.$result.append(rows_html);
			}
		}

		// a scroll page's loading rows stay at the list's end
		this.$result.children(".list-loading-row").appendTo(this.$result);
		this.rows_mobile = frappe.is_mobile();
		if (!frappe.is_mobile()) {
			this.apply_column_widths();
		}
		this.update_listview_classes(has_assignto, assign_to_count);
		// group labels run up to the first total, so they are measured once the widths are set
		if (this.grouped) this.grouped_rows.fit_labels();
		// Non-virtual path does not go through finalize_virtual_rows; restore bulk selection here.
		if (!this.should_use_virtualization()) {
			this.set_rows_as_checked();
		}
	}

	/** A scroll page adds only its rows: a phone would paint the rows on screen again. False to draw all. */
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
	}

	/** Preserve rendered column widths before rows are torn down and re-rendered. */
	capture_column_widths_from_dom() {
		if (frappe.is_mobile()) {
			return;
		}
		this.$result
			.find(".list-row-head .level-left .list-row-col[data-fieldname]")
			.each((_, el) => {
				const $el = $(el);
				const fieldname = $el.attr("data-fieldname");
				if (!fieldname || fieldname === "undefined") {
					return;
				}

				// exact, not rounded: pinning 94.5px as 95px shifts every column after it
				const width = $el[0].getBoundingClientRect().width;
				if (!width) {
					return;
				}

				const existing = flt(this.column_max_widths[fieldname]) || 0;
				this.column_max_widths[fieldname] = Math.max(existing, width);
			});
	}

	get_assignment_stats() {
		let has_assignto = false;
		let assign_to_count = 0;

		for (let doc of this.data) {
			if (!doc._assign) continue;
			const assign_to_length = JSON.parse(doc._assign)?.length || 0;
			assign_to_count = Math.max(
				assign_to_count,
				assign_to_length > this.max_number_of_avatars
					? this.max_number_of_avatars
					: assign_to_length
			);
		}
		has_assignto = assign_to_count > 0;

		return { has_assignto, assign_to_count };
	}

	// Virtual row-window logic is lazy-loaded from list_view_virtualization.js.

	/** Turn on virtual scrolling when this page has 2000+ rows. */
	should_use_virtualization() {
		if (this.view !== "List" || this.grouped) {
			return false;
		}

		if (this._virtualization_bundle_failed) {
			return false;
		}

		return this.data.length >= this.virtualization_threshold;
	}

	/** Drop checked rows that left the list after filter/pagination refresh. */
	prune_checked_docnames() {
		if (!this.checked_docnames.size) {
			return;
		}

		const valid_names = new Set(this.data.map((doc) => cstr(doc.name)));
		for (const name of this.checked_docnames) {
			if (!valid_names.has(name)) {
				this.checked_docnames.delete(name);
			}
		}
		if (!this.checked_docnames.size) this.on_row_checked();
	}

	/** Read checkbox docname; tolerates raw names with bare % (not URI-encoded). */
	get_checkbox_docname($checkbox) {
		const raw = $checkbox.attr("data-name") ?? $checkbox.data()?.name;
		if (!raw) {
			return "";
		}

		try {
			return cstr(decodeURIComponent(raw));
		} catch {
			return cstr(raw);
		}
	}

	find_checkbox_by_docname(docname) {
		// DOM lookup helper used by shift-select and test assertions.
		return this.$result.find(".list-row-checkbox").filter((_, el) => {
			return this.get_checkbox_docname($(el)) === docname;
		});
	}

	sync_checked_docname($checkbox) {
		const name = this.get_checkbox_docname($checkbox);
		if (!name) {
			return;
		}

		// Keep Set in sync with checkbox — selection survives when row scrolls out of the DOM.
		if ($checkbox.prop("checked")) {
			this.checked_docnames.add(name);
		} else {
			this.checked_docnames.delete(name);
		}
	}

	/**
	 * Mirror header select-all state into the Set source-of-truth.
	 * This keeps selection stable across virtualization rerenders and pagination changes.
	 */
	set_select_all_checked(checked) {
		if (checked) {
			this.data.forEach((doc) => this.checked_docnames.add(cstr(doc.name)));
			return;
		}

		this.checked_docnames.clear();
		this.grouped_rows?.unselect_all();
	}

	render_count(total) {
		if (this.list_view_settings?.disable_count) {
			return;
		}

		let me = this;
		let $count = this.get_count_element();
		$count.css("white-space", "nowrap");

		this.get_count_str(total).then((count) => {
			$count.html(`<span>${count}</span>`);
			this.sync_right_width();
			if (
				this.count_upper_bound &&
				(this.total_count == this.count_upper_bound || this.total_count == null)
			) {
				$count.data("es-tooltip")?.destroy();
				frappe.ui.tooltip($count, {
					text: __(
						"The count shown is an estimated count. Click here to see the accurate count."
					),
					delay: 600,
				});
				$count.css("cursor", "pointer");
				$count.on("click", () => {
					me.count_upper_bound = 0;
					$count.off("click");
					$count.data("es-tooltip").destroy();
					me.freeze();
					me.render_count();
					$count.css("cursor", "");
				});
			}
		});
	}

	get_count_element() {
		return this.$result?.find(".list-count");
	}

	get_header_html() {
		if (!this.columns) {
			return;
		}

		const subject_field = this.columns[0].df;
		const toggle_all = this.grouped
			? `<button type="button" class="level-item list-group-toggle-all btn-reset me-1 text-ink-gray-5"></button>`
			: "";
		let subject_html = `
			<span class="level-item select-like">
				<input class="list-header-checkbox list-check-all" type="checkbox" title="${__("Select All")}">
			</span>
			${toggle_all}
			<span class="level-item">${this.sort_label_html(
				subject_field.fieldname,
				__(subject_field.label)
			)}</span>
		`;
		const layout = this.list_filter?.get_active_layout();
		const can_resize = layout
			? this.list_filter.can_edit_layout(layout)
			: frappe.user.has_role("System Manager");
		let $columns = this.columns
			.map((col) => {
				const cell = this.get_header_cell(col);

				let html = "";
				if (col.type === "Subject") {
					html = subject_html;
				} else {
					const fieldname = col.type !== "Status" && col.df?.fieldname;
					const label = __(col.df?.label || col.type, null, col.df?.parent);
					html = fieldname
						? this.sort_label_html(fieldname, label)
						: `<span>${label}</span>`;
				}

				const resizeHandle =
					can_resize && cell.fieldname && col.type !== "Tag"
						? `<div class="list-col-resize-handle"></div>`
						: "";
				return `<div class="${cell.classes}" data-fieldname="${cell.fieldname}">${html}${resizeHandle}</div>
			`;
			})
			.join("");

		$columns += this.get_spacer_cells();

		const right_html = `
			<span class="list-count" style=""></span>
			<span class="level-item list-liked-by-me hidden-xs">
				<span title="${__("Liked by me")}">
					<svg class="icon icon-sm like-icon">
						<use href="#icon-heart"></use>
					</svg>
				</span>
			</span>
		`;

		return this.get_header_html_skeleton($columns, right_html);
	}

	sort_label_html(fieldname, label) {
		const escape = frappe.utils.escape_html;
		const title = escape(__("Click to sort by {0}", [label]));
		return `<span class="list-sort-label" data-sort-by="${fieldname}" title="${title}"><span class="truncate min-w-0">${escape(
			label
		)}</span><span class="list-sort-icon"></span></span>`;
	}

	/** A grouped list's call leaves out the rows' query; a change of sort or fields there is a change too. */
	no_change(args) {
		if (!this.grouped) return super.no_change(args);
		return super.no_change({ ...args, rows: this.grouped_rows.get_rows_key() });
	}

	sync_sort_indicators() {
		this.$result.find(".list-row-head [data-sort-by]").each((_, label) => {
			const sorted = label.dataset.sortBy === this.sort_by;
			const icon = sorted && this.sort_order === "desc" ? "arrow-down" : "arrow-up";
			label.classList.toggle("is-sorted", sorted);
			label.querySelector(".list-sort-icon").innerHTML = frappe.utils.icon(icon, "xs");
		});
	}

	/** The classes and data-fieldname of a column's header cell; group rows line up with them. */
	get_header_cell(col) {
		return {
			classes: [
				"list-row-col ellipsis",
				col.type == "Subject" ? "list-subject level" : "hidden-xs",
				col.type == "Tag" ? `tag-col ${!this.tags_shown ? "hide" : ""} ` : "",
				frappe.model.is_numeric_field(col.df) ? "text-right" : "",
			].join(" "),
			fieldname: col.type === "Status" ? "status_field" : col.df?.fieldname,
		};
	}

	get_spacer_cells() {
		const count =
			Number(Boolean(this.settings.button)) + Number(Boolean(this.settings.dropdown_button));
		return '<div class="list-row-col hidden-xs"></div>'.repeat(count);
	}

	get_header_html_skeleton(left = "", right = "") {
		return `
		<div class="list-row-container">
			<header class="level list-row-head">
				<div class="level-left list-header-subject">
					${left}
				</div>
				<div class="level-left checkbox-actions">
					<div class="level list-subject">
						<span class="level-item select-like">
							<input class="list-header-checkbox list-check-all" type="checkbox" title="${__("Unselect All")}">
						</span>
						<span class="level-item list-header-meta"></span>
					</div>
				</div>
				<div class="level-right">
					${right}
				</div>
			</header>
		</div>
		`;
	}

	get_left_html(doc) {
		let left_html = "";
		const mobile_columns = frappe.is_mobile() ? this.get_mobile_columns() : [];
		for (const col of this.columns) {
			if (!mobile_columns.includes(col)) {
				left_html += this.get_column_html(col, doc, false);
			}
		}

		const has_value = (col) => !!doc[col.df.fieldname] || doc[col.df.fieldname] === 0;
		const is_fixed_width = (df) =>
			frappe.model.is_numeric_field(df) ||
			["Date", "Datetime", "Time"].includes(df.fieldtype);
		let mobile_html = "";
		mobile_columns.forEach((col, i) => {
			const empty = !has_value(col);
			const no_seperator =
				empty || (i === 0 && mobile_columns[1] && !has_value(mobile_columns[1]));
			const classes = [
				"mobile-layout",
				no_seperator && "no-seperator",
				i === 0 && "mobile-layout-seperator",
				is_fixed_width(col.df) && "shrink-0",
				empty && "ps-2",
			].filter(Boolean);
			// the ID opens the row; as a filter it would leave just this one
			const html =
				col.df.fieldname === "name"
					? `<div class="list-row-col ellipsis">
						<span class="ellipsis"><span class="ellipsis">${frappe.utils.escape_html(doc.name)}</span></span>
					</div>`
					: this.get_column_html(col, doc, true);
			mobile_html += `<div class="${classes.join(" ")}">${html}</div>`;
		});
		if (mobile_html) {
			left_html += `<div class="mobile-layout-line flex min-w-0">${mobile_html}</div>`;
		}

		left_html += this.generate_button_html(doc);
		left_html += this.generate_dropdown_html(doc);

		return left_html;
	}

	get_right_html(doc) {
		return this.get_meta_html(doc);
	}

	get_mobile_columns() {
		// a column the group rows already show isn't repeated on each row
		const hidden = this.grouped ? this.grouped_rows.hidden_fields() : new Set();
		const shown = (col) => col?.type === "Field" && !hidden.has(col.df?.fieldname);
		const amount = this.get_mobile_amount_column();
		if (!amount) return [this.columns[3], this.columns[4]].filter(shown);
		const fields = this.columns.filter((col) => shown(col) && col.df?.fieldname);
		const id = fields.find((col) => col.df.fieldname === "name");
		const date = fields.find((col) => ["Date", "Datetime"].includes(col.df.fieldtype));
		const rest = fields.filter((col) => ![amount, id, date].includes(col));
		return [id, date, ...rest].filter(Boolean).slice(0, 2);
	}

	get_mobile_amount_column() {
		if (!this.phone_card) return;
		return this.columns.find(
			(col) => col.type === "Field" && col.df?.fieldtype === "Currency"
		);
	}

	get_mobile_amount_html(doc) {
		const col = this.get_mobile_amount_column();
		if (!col) return "";
		const { fieldname } = col.df;
		const formatter = this.settings.formatters?.[fieldname];
		const html = formatter
			? formatter(doc[fieldname], col.df, doc)
			: frappe.format(doc[fieldname], col.df, { inline: true }, doc);
		return `<span class="list-row-amount text-ink-gray-8 whitespace-nowrap">${html}</span>`;
	}

	get_list_row_html(doc, { virtual = false } = {}) {
		return this.get_list_row_html_skeleton(this.get_left_html(doc), this.get_right_html(doc), {
			virtual,
		});
	}

	get_list_row_html_skeleton(left = "", right = "", { virtual = false } = {}) {
		const virtual_attr = virtual ? ' data-virtual-row="1"' : "";
		return `
			<div class="list-row-container" tabindex="0"${virtual_attr}>
				<div class="level list-row">
					<div class="level-left ellipsis">
						${left}
					</div>
					<div class="level-right text-muted ellipsis">
						${right}
					</div>
				</div>
			</div>
		`;
	}

	get_column_html(col, doc, show_in_mobile) {
		if (col.type === "Status" || col.df?.options == "Workflow State") {
			const fieldname = col.type === "Status" ? "status_field" : col.df?.fieldname;
			if (!frappe.is_mobile() && cint(col.df?.width)) {
				this.column_max_widths[fieldname] = cint(col.df.width);
			}
			let show_workflow_state = col.df?.options == "Workflow State";
			return `
				<div class="list-row-col hidden-xs ellipsis" data-fieldname="${fieldname}">
					${this.get_indicator_html(doc, show_workflow_state)}
				</div>
			`;
		}

		if (col.type === "Tag") {
			const tags_display_class = !this.tags_shown ? "hide" : "";
			let tags_html = doc._user_tags
				? this.get_tags_html(doc._user_tags, 2, true)
				: '<div class="tags-empty">-</div>';
			return `
				<div class="list-row-col tag-col ${tags_display_class} hidden-xs ellipsis">
					${tags_html}
				</div>
			`;
		}

		const df = col.df || {};
		const label = df.label;
		const fieldname = df.fieldname;
		const link_title_fieldname = this.link_field_title_fields[fieldname];
		const value = doc[fieldname] || "";
		let value_display = link_title_fieldname
			? doc[fieldname + "_" + link_title_fieldname] || value
			: value;

		let translated_doctypes = frappe.boot?.translated_doctypes || [];
		if (translated_doctypes.includes(df.options)) {
			value_display = __(value_display);
		}

		const format = () => {
			if (df.fieldtype === "Percent") {
				return frappe.ui.progress.html({ value: flt(value), size: "md" });
			} else if (df.fieldtype === "Data") {
				return frappe.format(frappe.utils.escape_html(value), df, null, doc);
			} else {
				return frappe.format(value, df, null, doc);
			}
		};

		const field_html = () => {
			let html;
			let _value;
			const escaped_fieldname = frappe.utils.escape_html(cstr(fieldname));
			const escaped_value = frappe.utils.escape_html(cstr(value));
			let strip_html_required =
				df.fieldtype == "Text Editor" ||
				(df.fetch_from && ["Text", "Small Text"].includes(df.fieldtype));

			if (strip_html_required) {
				_value = strip_html(value_display);
			} else {
				_value =
					typeof value_display === "string"
						? frappe.utils.escape_html(value_display)
						: value_display;
			}

			if (df.fieldtype === "Rating") {
				let out_of_ratings = df.options || 5;
				_value = _value * out_of_ratings;
			}

			const title_value = strip_html_required
				? frappe.utils.escape_html(frappe.utils.html2text(cstr(value_display)))
				: typeof value_display === "string"
				? _value
				: frappe.utils.escape_html(_value);

			let masked_fields = frappe.get_meta(this.doctype).masked_fields || [];
			let is_masked = masked_fields.includes(df.fieldname);

			let filterable = is_masked ? "no-underline" : " filterable";

			if (df.fieldtype === "Image") {
				html = df.options
					? `<img src="${frappe.utils.escape_html(doc[df.options])}"
					style="max-height: 30px; max-width: 100%;">`
					: `<div class="missing-image small">
						${frappe.utils.icon("ban")}
					</div>`;
			} else if (df.fieldtype === "Select") {
				html = _value
					? frappe.ui.badge.html({
							label: __(value_display),
							theme: frappe.utils.guess_colour(value_display),
							css_class: `${filterable} ellipsis`.trim(),
							attrs: {
								"data-filter": `${fieldname},=,${cstr(value)}`,
							},
					  })
					: "";
			} else if (df.fieldtype === "Link") {
				html = `<a class="${filterable} ellipsis "
					data-filter="${escaped_fieldname},=,${escaped_value}">
					${_value}
				</a>`;
			} else if (frappe.model.html_fieldtypes.includes(df.fieldtype)) {
				html = `<span class="ellipsis">
					${_value}
				</span>`;
			} else if (df.fieldtype === "Percent") {
				return `<div style="width: 100%;"
					title="${__(label)}: ${title_value}">
					${format()}
				</div>`;
			} else {
				html = `<a class="${filterable} ellipsis"
					data-filter="${escaped_fieldname},=,${escaped_value}">
					${format()}
				</a>`;
			}

			return `<span class="ellipsis"
				title="${__(label)}: ${title_value}">
				${html}
			</span>`;
		};

		const class_map = {
			Subject: "list-subject level",
			Field: !show_in_mobile ? "hidden-xs" : "",
		};
		let css_class = [
			"list-row-col ellipsis",
			class_map[col.type],
			frappe.model.is_numeric_field(df) ? "text-right" : "",
		].join(" ");

		let column_html;
		const formatter = this.settings.formatters?.[fieldname];
		if (formatter && col.type !== "Subject") {
			column_html = this.settings.formatters[fieldname](value, df, doc);
		} else {
			column_html = {
				Subject: this.get_subject_element(doc, value_display).innerHTML,
				Field: field_html(),
			}[col.type];
		}

		if (frappe.is_mobile() && col.type == "Subject" && this.get_seen_class(doc)) {
			css_class += " bold";
		}

		if (!frappe.is_mobile() && cint(col.df?.width)) {
			const width = cint(col.df.width);
			const existing = flt(this.column_max_widths[fieldname]) || 0;
			this.column_max_widths[fieldname] = Math.max(existing, width);
		}

		return `
			<div class="${css_class}" data-fieldname="${fieldname}">
				${column_html}
			</div>
		`;
	}

	/**
	 * Applies dynamically calculated widths to elements based on their respective class names.
	 * Iterates through `column_max_widths` and sets the `width` and `flex` styles for each column.
	 * The width for each column is applied as both a fixed `width` and a flexible `flex` property.
	 */
	apply_column_widths($rows) {
		if (this.list_view_settings?.disable_scrolling) return;
		const MIN_WIDTH = 50;
		const MAX_WIDTH = 400;
		// rows added to the list need only the widths the rest already has; a changed width goes to every row
		const widths = JSON.stringify(this.column_max_widths);
		const $scope = $rows && widths === this.applied_column_widths ? $rows : this.$result;
		this.applied_column_widths = widths;
		Object.entries(this.column_max_widths).forEach(([fieldname, width]) => {
			const clamped = Math.min(MAX_WIDTH, Math.max(MIN_WIDTH, width));
			$scope.find(`.level-left .list-row-col[data-fieldname="${fieldname}"]`).css({
				width: clamped,
				flex: `0 0 ${clamped}px`,
			});
		});
	}

	update_listview_classes(has_assignto, assign_to_count) {
		// widest comment count on the page, in characters ("99+" is 3); sizes the count slot
		const count_length = this.data.reduce(
			(max, doc) => Math.max(max, Math.min(3, String(doc._comment_count || 0).length)),
			1
		);
		this.$result.attr("data-comment-count-length", count_length);

		// add class to result to indetify that it has assignto
		this.$result.removeClass("assign-to-length-1 assign-to-length-2 assign-to-length-3");
		if (has_assignto) {
			this.$result.addClass(["has-assign-to", `assign-to-length-${assign_to_count}`]);
			this.$result.removeClass("no-assign-to");
		} else {
			this.$result.removeClass("has-assign-to");
			this.$result.addClass("no-assign-to");
		}

		// disable scrolling
		if (this.list_view_settings?.disable_scrolling && !frappe.is_mobile()) {
			this.parent.page.main.parent().addClass("disable-scrolling");
		}

		this.toggle_right_border();
		this.sync_right_width();
	}

	toggle_right_border() {
		const result_container = this.$result.parent()[0];
		this.$result
			.find(".list-row-container .list-row .level-right")
			.toggleClass("border-0", result_container.scrollWidth <= result_container.clientWidth);
	}

	// The header's right side holds the count, each row's the timestamp and comment
	// count. Give them all the widest one, so the columns to their left line up.
	// Runs again once the count arrives, as it can be the widest.
	sync_right_width($rows) {
		const result = this.$result?.[0];
		if (!result) return;
		// added rows already take the shared width, so measuring them can only widen it
		const shared = parseFloat(result.style.getPropertyValue("--list-right-width"));
		if ($rows && shared && !frappe.is_mobile()) {
			const added = $rows.find(".list-row .level-right").toArray();
			const width = Math.max(shared, ...added.map((el) => el.getBoundingClientRect().width));
			if (width > shared) result.style.setProperty("--list-right-width", `${width}px`);
			return;
		}
		result.style.removeProperty("--list-right-width");
		const sides = result.querySelectorAll(
			".list-row-head .level-right, .list-row-container .list-row .level-right"
		);
		if (frappe.is_mobile() || sides.length < 2) return;
		const width = Math.max(...Array.from(sides, (el) => el.getBoundingClientRect().width));
		result.style.setProperty("--list-right-width", `${width}px`);
	}

	get_tags_html(user_tags, limit = null, colored = false) {
		let get_tag_html = (tag) => {
			let color = "",
				style = "";
			if (tag) {
				if (colored) {
					color = frappe.get_palette(tag);
					style =
						frappe.tags.color_style(tag) ||
						`background-color: var(${color[0]}); color: var(${color[1]})`;
				}

				return `<div class="tag-pill ellipsis" title="${frappe.utils.escape_html(
					tag
				)}" style="${style}">${tag}</div>`;
			}
		};
		user_tags = (user_tags || "").split(",");
		if (limit !== null) {
			// if there is a limit apply it
			user_tags = user_tags.slice(0, limit);
		}
		return user_tags.map(get_tag_html).join("");
	}

	get_meta_html(doc) {
		let html = "";

		const modified = comment_when(doc.modified, true);
		const amount_html = frappe.is_mobile() ? this.get_mobile_amount_html(doc) : "";

		let assigned_to = ``;

		let assigned_users = doc._assign ? JSON.parse(doc._assign) : [];
		if (assigned_users.length) {
			// clicking an avatar filters the list by that assignee (setup_filterable)
			const avatars = assigned_users.map((user) => {
				const { fullname, image } = frappe.user_info(user);
				return {
					label: fullname,
					image,
					css_class: "filterable",
					attrs: { "data-filter": `_assign,=,${user}` },
				};
			});
			assigned_to = `<div class="list-assignments flex items-center">
					${frappe.ui.avatar_group.html({
						avatars,
						max: this.max_number_of_avatars - 1,
						size: "md",
					})}
				</div>`;
		}

		let comment_count = null;
		if (this.list_view_settings && !this.list_view_settings.disable_comment_count) {
			comment_count = `<span class="comment-count">
				${frappe.utils.icon("message-circle")}
				<span class="count">${doc._comment_count > 99 ? "99+" : doc._comment_count || 0}</span>
			</span>`;
		}

		html += `
			<div class="level-item list-row-activity hidden-xs">
				<div class="list-assignments-container hidden-md hidden-xs flex">
					${assigned_to}
				</div>
				<span class="modified">${modified}</span>
				${comment_count || ""}
				${comment_count ? '<span class="mx-2">·</span>' : ""}
				<span class="list-row-like hidden-xs" style="margin-bottom: 1px;">
					${this.get_like_html(doc)}
				</span>
			</div>
			<div class="level-item visible-xs text-right ${amount_html && "flex-col items-end gap-0.5"}">
				${amount_html}
				${this.get_indicator_html(doc)}
			</div>
		`;

		return html;
	}

	generate_button_html(doc) {
		let button_container = "";
		if (this.settings.button) {
			const button_html = `
				<button class="btn btn-action btn-default btn-xs ellipsis"
					data-name="${frappe.utils.escape_html(doc.name)}"
					title="${frappe.utils.escape_html(this.settings.button.get_description(doc))}">
						${this.settings.button.get_label(doc)}
				</button>
			`;
			button_container += `
				<div class="list-row-col ellipsis hidden-xs">
					${this.settings.button.show(doc) ? button_html : "<span></span>"}
				</div>
			`;
		}

		return button_container;
	}

	generate_dropdown_html(doc) {
		let dropdown_container = "";

		if (this.settings.dropdown_button) {
			let dropdown_buttons = "";
			if (this.get_dropdown_buttons(doc).length) {
				dropdown_buttons = `
					<button type="button" class="btn btn-xs btn-default ellipsis">
						${this.settings.dropdown_button.get_label}
						${frappe.utils.icon("chevrons-up-down", "xs")}
					</button>
				`;
			}

			dropdown_container = `
				<div class="list-row-col hidden-xs inner-group-button" data-name="${frappe.utils.escape_html(
					doc.name
				)}" data-label="${this.settings.dropdown_button.get_label}">
					${dropdown_buttons}
				</div>
			`;
		}
		return dropdown_container;
	}

	get_dropdown_buttons(doc) {
		return this.settings.dropdown_button.buttons.filter(
			(button) => !button.show || button.show(doc)
		);
	}

	apply_styles_basedon_dropdown() {
		if ($(".list-actions").length > 0 && $(".inner-group-button").length > 0) {
			$(".list-row .level-left, .list-row-head .level-left").css({
				flex: "2",
				"min-width": "72%",
			});
		}
	}

	/** `total`: a record count already fetched; a grouped list then only redraws its text. */
	get_count_str(total) {
		if (this.grouped) {
			if (total !== undefined) return Promise.resolve(this.grouped_rows.count_text(total));
			const filters = this.get_filters_for_args();
			const limit = this.count_upper_bound;
			return frappe.db
				.count(this.doctype, { filters, limit }, Boolean(limit))
				.then((total) => {
					this.total_count = total;
					return this.grouped_rows.count_text(total);
				});
		}
		let current_count = this.data.length;
		let count_without_children = this.data.uniqBy((d) => d.name).length;

		return frappe.db
			.count(
				this.doctype,
				{
					filters: this.get_filters_for_args(),
					limit: this.count_upper_bound,
				},
				Boolean(this.count_upper_bound)
			)
			.then((total_count) => {
				this.total_count = total_count;
				this.count_without_children =
					count_without_children !== current_count ? count_without_children : undefined;

				let count_str;
				if (current_count > this.total_count) {
					count_str = `${format_number(current_count, null, 0)}+`;
				} else {
					count_str = this.format_total_count(this.total_count);
				}

				let str = __("{0} of {1}", [format_number(current_count, null, 0), count_str]);
				if (this.count_without_children) {
					str = __("{0} of {1} ({2} rows with children)", [
						count_without_children,
						count_str,
						current_count,
					]);
				}
				return str;
			});
	}

	/** "1,000+" at the count's upper bound, "??" when the count isn't known. */
	format_total_count(total) {
		if (total == null) return "??";
		if (this.count_upper_bound && total === this.count_upper_bound) {
			return `${format_number(total - 1, null, 0)}+`;
		}
		return format_number(total, null, 0);
	}

	get_form_link(doc) {
		if (this.settings.get_form_link) {
			return this.settings.get_form_link(doc);
		}

		return `/desk/${encodeURIComponent(
			frappe.router.slug(frappe.router.doctype_layout || this.doctype)
		)}/${encodeURIComponent(cstr(doc.name))}`;
	}

	get_seen_class(doc) {
		const seen_by = doc._seen ? JSON.parse(doc._seen) : [];
		return seen_by.includes(frappe.session.user) ? "" : "bold";
	}

	get_like_html(doc) {
		const liked_by = doc._liked_by ? JSON.parse(doc._liked_by) : [];
		const is_liked = liked_by.includes(frappe.session.user);
		const title = liked_by.map((u) => frappe.user_info(u).fullname).join(", ");

		const div = document.createElement("div");
		div.appendChild(
			this._element_factory.get_like_element(doc.name, is_liked, liked_by, title)
		);

		return div.innerHTML;
	}

	get_subject_element(doc, title) {
		const ef = this._element_factory;
		const div = document.createElement("div");
		const checkboxspan = ef.get_checkboxspan_element();

		const ellipsisSpan = document.createElement("span");
		const seen = this.get_seen_class(doc);
		if (seen) {
			ellipsisSpan.classList.add("level-item", seen, "ellipsis");
		}

		div.appendChild(checkboxspan).appendChild(ef.get_checkbox_element(doc.name, title));
		div.appendChild(ellipsisSpan).appendChild(
			ef.get_link_element(
				doc.name,
				this.get_form_link(doc),
				this.get_subject_text(doc, title)
			)
		);

		return div;
	}

	get_subject_text(doc, title) {
		const subject_field = this.columns[0].df;
		let value = title || doc[subject_field.fieldname];
		if (this.settings.formatters && this.settings.formatters[subject_field.fieldname]) {
			let formatter = this.settings.formatters[subject_field.fieldname];
			value = formatter(value, subject_field, doc);
		}

		if (!value) {
			value = doc.name;
		}

		if (frappe.model.html_fieldtypes.includes(subject_field.fieldtype)) {
			// NOTE: this is very slow, so only do it for HTML fields
			return frappe.utils.html2text(value);
		} else {
			return value;
		}
	}

	get_indicator_html(doc, show_workflow_state) {
		const indicator = frappe.get_indicator(doc, this.doctype, show_workflow_state);
		// sequence is important
		const docstatus_description = [
			__("Document is in draft state"),
			__("Document has been submitted"),
			__("Document has been cancelled"),
		];
		const title = docstatus_description[doc.docstatus || 0];
		if (indicator) {
			return frappe.ui.badge.html({
				label: cstr(indicator[0] || ""),
				theme: cstr(indicator[1] || ""),
				title,
				css_class: "filterable ellipsis",
				attrs: {
					"data-filter": cstr(indicator[2] || ""),
					"data-filter-dynamic": "1",
				},
			});
		}
		return "";
	}

	get_indicator_dot(doc) {
		const indicator = frappe.get_indicator(doc, this.doctype);
		if (!indicator) return "";
		return `<span class='indicator ${indicator[1]}' title='${indicator[0]}'></span>`;
	}

	get_image_url(doc) {
		let url = doc.image ? doc.image : doc[this.meta.image_field];
		// absolute url for mobile
		return url || null;
	}

	setup_events() {
		this.setup_filterable();
		this.setup_sort_by();
		this.setup_list_click();
		this.setup_long_press();
		this.setup_phone_card_change();
		this.setup_drag_click();
		this.setup_tag_visibility();
		this.setup_new_doc_event();
		this.setup_check_events();
		this.setup_like();
		this.setup_realtime_updates();
		this.setup_action_handler();
		this.setup_keyboard_navigation();
		new ResizeObserver(() => this.toggle_right_border()).observe(this.$result.parent()[0]);
	}

	setup_keyboard_navigation() {
		let focus_first_row = () => {
			this.$result.find(".list-row-container:first").focus();
		};
		// rows on screen in order: in a grouped list they sit in different groups
		let focus_step = (by) => {
			const rows = this.$result.find(".list-row-container[tabindex]:visible").toArray();
			rows[rows.indexOf(document.activeElement) + by]?.focus();
		};
		let focus_next = () => focus_step(1);
		let focus_prev = () => focus_step(-1);
		let list_row_focused = () => {
			return $(document.activeElement).is(".list-row-container");
		};
		let check_row = ($row) => {
			// a Check column's box is a filter link, not the row's selection
			let $input = $row.find(".list-row-checkbox, .list-group-checkbox");
			$input.click();
		};
		// a group's checkbox ticks its whole group: range selection steps over it
		let check_range_row = ($row) => $row && !$row.is(".list-group-row") && check_row($row);
		let get_list_row_if_focused = () =>
			list_row_focused() ? $(document.activeElement) : null;

		let is_current_page = () => this.page.wrapper.is(":visible");
		let is_input_focused = () => $(document.activeElement).is("input");

		let handle_navigation = (direction) => {
			if (!is_current_page() || is_input_focused()) return false;

			let $list_row = get_list_row_if_focused();
			if ($list_row) {
				direction === "down" ? focus_next() : focus_prev();
			} else {
				focus_first_row();
			}
		};

		frappe.ui.keys.add_shortcut({
			shortcut: "down",
			action: () => handle_navigation("down"),
			description: __("Navigate list down", null, "Description of a list view shortcut"),
			page: this.page,
		});

		frappe.ui.keys.add_shortcut({
			shortcut: "up",
			action: () => handle_navigation("up"),
			description: __("Navigate list up", null, "Description of a list view shortcut"),
			page: this.page,
		});

		frappe.ui.keys.add_shortcut({
			shortcut: "shift+down",
			action: () => {
				if (!is_current_page() || is_input_focused()) return false;
				let $list_row = get_list_row_if_focused();
				check_range_row($list_row);
				focus_next();
			},
			description: __(
				"Select multiple list items",
				null,
				"Description of a list view shortcut"
			),
			page: this.page,
		});

		frappe.ui.keys.add_shortcut({
			shortcut: "shift+up",
			action: () => {
				if (!is_current_page() || is_input_focused()) return false;
				let $list_row = get_list_row_if_focused();
				check_range_row($list_row);
				focus_prev();
			},
			description: __(
				"Select multiple list items",
				null,
				"Description of a list view shortcut"
			),
			page: this.page,
		});

		frappe.ui.keys.add_shortcut({
			shortcut: "enter",
			action: () => {
				let $list_row = get_list_row_if_focused();
				if ($list_row) {
					$list_row.find("a[data-name]")[0].click();
					return true;
				}
				return false;
			},
			description: __("Open list item", null, "Description of a list view shortcut"),
			page: this.page,
		});

		frappe.ui.keys.add_shortcut({
			shortcut: "space",
			action: () => {
				let $list_row = get_list_row_if_focused();
				if ($list_row) {
					check_row($list_row);
					return true;
				}
				return false;
			},
			description: __("Select list item", null, "Description of a list view shortcut"),
			page: this.page,
		});
	}

	setup_filterable() {
		// filterable events
		this.$result.on("click", ".filterable", (e) => {
			if (e.metaKey || e.ctrlKey) return;
			e.stopPropagation();
			const $this = $(e.currentTarget);
			// Indicator filters may use relative values; field cells contain literal document values.
			const resolve_dynamic_values = $this.attr("data-filter-dynamic") === "1";
			const filters = $this.attr("data-filter").split("|");
			const filters_to_apply = filters.map((f) => {
				f = f.split(",");
				const df = resolve_dynamic_values && frappe.meta.get_field(this.doctype, f[0]);
				if (f[2] === "Today" && df && ["Date", "Datetime"].includes(df.fieldtype)) {
					f[2] = frappe.datetime.get_today();
				} else if (f[2] === "User" && df?.fieldtype === "Link" && df.options === "User") {
					f[2] = frappe.session.user;
				}
				this.filter_area.remove(f[0]);
				return [this.doctype, f[0], f[1], f.slice(2).join(",")];
			});
			this.filter_area.add(filters_to_apply);
		});
	}

	/** The order a column's third click goes back to. */
	get_default_sort() {
		return {
			sort_by: this.meta.sort_field || "creation",
			sort_order: (this.meta.sort_order || "desc").toLowerCase(),
		};
	}

	setup_sort_by() {
		this.$result.on("click", "[data-sort-by]", (e) => {
			let sort_by = e.currentTarget.getAttribute("data-sort-by");
			if (!sort_by) return;
			let sort_order = "asc";
			if (this.sort_by === sort_by && this.sort_order === "asc") {
				sort_order = "desc";
			} else if (this.sort_by === sort_by) {
				({ sort_by, sort_order } = this.get_default_sort());
				if (sort_by === this.sort_by && sort_order === this.sort_order) sort_order = "asc";
			}
			this.sort_selector.set_value(sort_by, sort_order);
			this.on_sort_change(sort_by, sort_order);
		});
	}

	setup_list_click() {
		this.$result.on("click", ".list-row, .image-view-header, .file-header", (e) => {
			const $target = $(e.target);
			// tick checkbox if Ctrl/Meta key is pressed
			if ((e.ctrlKey || e.metaKey) && !$target.is("a")) {
				const $list_row = $(e.currentTarget);
				const $check = $list_row.find(".list-row-checkbox");
				// through the change handler, so a record's copies in other groups follow
				$check.prop("checked", !$check.prop("checked")).trigger("change");
				e.preventDefault();
				return;
			}

			if ($target.closest(".inner-group-button > button").length) return true;

			// don't open form when checkbox, like, filterable are clicked
			if (
				$target.hasClass("filterable") ||
				$target.hasClass("select-like") ||
				$target.hasClass("file-select") ||
				$target.hasClass("list-row-like") ||
				$target.is(":checkbox")
			) {
				e.stopPropagation();
				return;
			}

			// link, let the event be handled via set_route
			if ($target.is("a")) return;

			// clicked on the row, open form
			const $row = $(e.currentTarget);
			const link = $row.find(".list-subject a").get(0);
			if (link) {
				frappe.set_route(link.pathname);
				return false;
			}
		});
	}

	setup_long_press() {
		let timer = null;
		let start = null;
		const cancel = () => {
			clearTimeout(timer);
			timer = null;
		};
		this.$result.on("pointerdown", ".list-row-container", (e) => {
			this.long_pressed = false;
			if (e.pointerType !== "touch" || !frappe.is_mobile()) return;
			const $checkbox = $(e.currentTarget).find(".list-row-checkbox");
			if (!$checkbox.length || $(e.target).is(":checkbox")) return;
			start = { x: e.clientX, y: e.clientY };
			cancel();
			timer = setTimeout(() => {
				timer = null;
				// the rows were redrawn under the finger, so this one is gone
				if (!$checkbox[0].isConnected) return;
				this.long_pressed = true;
				// before the click swallowing below, which would take the iOS tick's own click
				frappe.utils.haptic();
				// the click that ends a long press would open the row, or land on the sheet's scrim
				const swallow = (event) => {
					event.preventDefault();
					event.stopPropagation();
				};
				window.addEventListener("click", swallow, { capture: true, once: true });
				window.addEventListener(
					"pointerdown",
					() => window.removeEventListener("click", swallow, true),
					{ capture: true, once: true }
				);
				$checkbox.prop("checked", true).trigger("change");
				// the menu shows the workflow actions this row allows
				Promise.resolve(this.toggle_workflow_actions()).finally(() =>
					this.page.actions_dropdown.open()
				);
			}, LONG_PRESS_MS);
		});
		this.$result.on("pointermove", ".list-row-container", (e) => {
			if (!timer) return;
			const moved = Math.hypot(e.clientX - start.x, e.clientY - start.y);
			if (moved > LONG_PRESS_SLOP_PX) cancel();
		});
		this.$result.on("pointerup pointercancel", ".list-row-container", cancel);
		// the phone's own long-press menu
		this.$result.on("contextmenu", ".list-row-container", (e) => {
			if (timer || this.long_pressed) e.preventDefault();
		});
	}

	// the phone card puts the amount on the title's line, so turning the phone redraws the rows
	setup_phone_card_change() {
		const query = window.matchMedia(PHONE_CARD_QUERY);
		this.phone_card = query.matches;
		query.addEventListener("change", () => {
			this.phone_card = query.matches;
			if (frappe.get_route_str() === this.page_name) this.render_list();
		});
	}

	setup_drag_click() {
		/*
			Click on the check box in the list view and
			drag through the rows to select.

			Do it again to unselect.

			If the first click is on checked checkbox, then it will unselect rows on drag,
			else if it is unchecked checkbox, it will select rows on drag.
		*/
		this.dragClick = false;
		this.$result.on("mousedown", ".list-row-checkbox", (e) => {
			e.stopPropagation?.();
			e.preventDefault?.();
			this.dragClick = true;
			this.check = !e.target.checked;
		});
		$(document).on("mouseup", () => {
			this.dragClick = false;
		});
		this.$result.on("mousemove", ".level.list-row", (e) => {
			if (this.dragClick) {
				this.check_row_on_drag(e, this.check);
			}
		});
	}

	check_row_on_drag(event, check = true) {
		$(event.target).find(".list-row-checkbox").prop("checked", check).trigger("change");
	}

	setup_action_handler() {
		// by name: rows drawn before others loaded (a grouped list) keep an old index
		const doc_of = ($button) => {
			const name = $button.closest("[data-name]").attr("data-name");
			return this.data.find((doc) => String(doc.name) === name);
		};
		this.$result.on("click", ".btn-action", (e) => {
			const $button = $(e.currentTarget);
			const doc = doc_of($button);
			this.settings.button.action(doc);
			e.stopPropagation();
			return false;
		});

		this.$result.on("click", ".inner-group-button > button", (e) => {
			const $group = $(e.currentTarget).parent();
			if ($group.data("es_dropdown")) return;
			const doc = doc_of($(e.currentTarget));
			const dropdown = new frappe.ui.Dropdown({
				trigger: e.currentTarget,
				options: () =>
					this.get_dropdown_buttons(doc).map((button) => ({
						label: button.get_label,
						description: button.get_description?.(doc),
						onclick: () => button.action?.(doc),
					})),
			});
			$group.data("es_dropdown", dropdown);
			dropdown.open();
		});
	}

	setup_check_events() {
		this.$result.on("change", "input[type=checkbox]", (e) => {
			const $target = $(e.currentTarget);

			if ($target.is(".list-header-subject .list-check-all")) {
				const $check = this.$result.find(".checkbox-actions .list-check-all");
				$check.prop("checked", $target.prop("checked"));
				$check.trigger("change");
			} else if ($target.is(".checkbox-actions .list-check-all")) {
				const checked = !this.is_partly_checked() && $target.prop("checked");
				$target.prop("checked", checked);

				const $check = this.$result.find(".list-header-subject .list-check-all");
				$check.prop("checked", checked);

				this.set_select_all_checked(checked);
				this.$result.find(".list-row-checkbox").prop("checked", checked);
			} else if ($target.is(".list-row-checkbox")) {
				this.sync_checked_docname($target);
			} else if ($target.attr("data-parent")) {
				this.$result
					.find(`.${$target.attr("data-parent")}`)
					.find(".list-row-checkbox")
					.each((_, el) => {
						const $checkbox = $(el);
						$checkbox.prop("checked", $target.prop("checked"));
						this.sync_checked_docname($checkbox);
					});
			}

			this.on_row_checked();
		});

		this.$result.on("click", ".list-row-checkbox", (e) => {
			const $target = $(e.currentTarget);

			// shift select checkboxes
			if (e.shiftKey && this.$checkbox_cursor && !$target.is(this.$checkbox_cursor)) {
				const name_1 = this.get_checkbox_docname(this.$checkbox_cursor);
				const name_2 = this.get_checkbox_docname($target);
				// a grouped list's rows of closed groups are loaded but not on screen
				const rows = this.grouped
					? this.$result
							.find(".list-row-checkbox:visible")
							.toArray()
							.map((el) => ({ name: this.get_checkbox_docname($(el)) }))
					: this.data.map((d) => ({ name: cstr(d.name) }));
				const index_1 = rows.findIndex((d) => d.name === name_1);
				const index_2 = rows.findIndex((d) => d.name === name_2);
				let [min_index, max_index] = [index_1, index_2];

				if (min_index > max_index) {
					[min_index, max_index] = [max_index, min_index];
				}

				let docnames = rows.slice(min_index + 1, max_index).map((d) => d.name);
				docnames.forEach((name) => this.checked_docnames.add(name));
				docnames.forEach((name) => {
					this.find_checkbox_by_docname(name).prop("checked", true);
				});
			}

			this.$checkbox_cursor = $target;
		});
	}

	// Workflow actions refresh when the SELECTION changes
	// instead — the store is settled before the menu is ever opened, rather
	// than mutating under an open menu. Lazily built so ReportView (which
	// overrides setup_events) inherits it too.
	debounced_toggle_workflow_actions() {
		if (!this._debounced_toggle_workflow_actions) {
			this._debounced_toggle_workflow_actions = frappe.utils.debounce(
				() => this.toggle_workflow_actions(),
				300
			);
		}
		this._debounced_toggle_workflow_actions();
	}

	setup_like() {
		this.$result.on("click", ".like-action", (e) => {
			const $this = $(e.currentTarget);
			const { doctype, name } = $this.data();
			frappe.ui.toggle_like($this, doctype, name);

			return false;
		});

		this.$result.on("click", ".list-liked-by-me", (e) => {
			const $this = $(e.currentTarget);
			$this.toggleClass("liked");

			if ($this.hasClass("liked")) {
				this.filter_area.add(this.doctype, "_liked_by", "=", frappe.session.user);
			} else {
				this.filter_area.remove("_liked_by");
			}
		});
	}

	setup_new_doc_event() {
		this.$no_result.find(".btn-new-doc").click(() => {
			if (this.settings.primary_action) {
				this.settings.primary_action();
			} else {
				this.make_new_doc();
			}
		});
		this.$no_result.find(".btn-import-doc").click(() => this.open_import_dialog());
	}

	setup_tag_visibility() {
		this.tags_shown = this.list_view_settings?.show_tags;
	}

	setup_realtime_updates() {
		this.pending_document_refreshes = [];

		if (this.list_view_settings?.disable_auto_refresh || this.realtime_events_setup) {
			return;
		}
		frappe.realtime.doctype_subscribe(this.doctype);
		frappe.realtime.off("list_update");
		frappe.realtime.on("list_update", (data) => {
			if (data?.doctype !== this.doctype) {
				return;
			}

			// if some bulk operation is happening by selecting list items, don't refresh
			if (this.checked_docnames.size) {
				return;
			}

			if (this.avoid_realtime_update()) {
				return;
			}

			// Bulk imports publish no doc name.
			if (!data.name) {
				this.refresh();
				return;
			}

			this.pending_document_refreshes.push(data);
			this.debounced_refresh();
		});
		if (this.meta.enable_upload_first_workflow && !this.attachment_queue_listener) {
			this.attachment_queue_listener = (data) => {
				if (data?.document_type === this.doctype) this.notify_pending_attachments();
			};
			frappe.realtime.on("attachment_queue_update", this.attachment_queue_listener);
		}
		this.realtime_events_setup = true;
	}

	disable_realtime_updates() {
		// The handler stays bound, so later updates land here again.
		if (!this.realtime_events_setup) return;
		frappe.realtime.doctype_unsubscribe(this.doctype);
		this.realtime_events_setup = false;
	}

	process_document_refreshes() {
		if (!this.pending_document_refreshes.length) return;

		const route = frappe.get_route() || [];
		if (!cur_list || route[0] != "List" || cur_list.doctype != route[1]) {
			// wait till user is back on list view before refreshing
			this.pending_document_refreshes = [];
			this.disable_realtime_updates();
			return;
		}

		const names = this.pending_document_refreshes.map((d) => d.name);
		this.pending_document_refreshes = this.pending_document_refreshes.filter(
			(d) => names.indexOf(d.name) === -1
		);

		if (!names.length) return;

		// a changed row can move to another group: draw the groups again, keeping open ones open
		if (this.grouped) {
			// with every group loaded so far, or on its way (Load More), in one page
			this.reset_defaults();
			this.last_args = null;
			// a page still on its way was asked for before the change
			this.refresh_id = (this.refresh_id || 0) + 1;
			// not throttled: a scroll page started in the wait would take its place
			return this.refresh_now();
		}

		// filters to get only the doc with this name
		const call_args = this.get_call_args();
		call_args.args.filters.push([this.doctype, "name", "in", names]);
		call_args.args.start = 0;

		frappe.call(call_args).then((r) => {
			const data = this.get_rows(r);

			if (!data.length) {
				// this doc was changed and should not be visible
				// in the listview according to filters applied
				// let's remove it manually
				this.data = this.data.filter((d) => !names.includes(d.name));
				this.remove_list_items(names);
				this.render_count();
				return;
			}

			data.forEach((datum) => {
				const index = this.data.findIndex((doc) => doc.name === datum.name);

				if (index === -1) {
					// append new data
					this.data.push(datum);
				} else {
					// update this data in place
					this.data[index] = datum;
				}
			});

			this.data.sort((a, b) => {
				const a_value = a[this.sort_by] || "";
				const b_value = b[this.sort_by] || "";

				let return_value = 0;
				if (a_value > b_value) {
					return_value = 1;
				}

				if (b_value > a_value) {
					return_value = -1;
				}

				if (this.sort_order === "desc") {
					return_value = -return_value;
				}
				return return_value;
			});
			if (this.checked_docnames.size) {
				this.set_rows_as_checked();
			}
			this.toggle_result_area();
			this.render_list();
			this.render_count();
		});
	}

	avoid_realtime_update() {
		if (this.filter_area?.is_being_edited()) {
			return true;
		}
		// this is set when a bulk operation is called from a list view which might update the list view
		// this is to avoid the list view from refreshing a lot of times
		// the list view is updated once after the bulk operation is complete
		if (this.disable_list_update) {
			return true;
		}
		return false;
	}

	remove_list_items(names) {
		for (let name of names) {
			this.checked_docnames.delete(name);
			this.$result
				.find(`.list-row-checkbox[data-name='${name.replace(/'/g, "\\'")}']`)
				.closest(".list-row-container")
				.remove();
		}
	}

	set_rows_as_checked() {
		if (!this.checked_docnames.size) {
			return;
		}

		// Step 1: Walk visible rows once and resolve each checkbox docname.
		// Step 2: Mark checked from Set membership, so off-screen selections remain source-of-truth.
		// Step 3: Refresh header/action state from checked_docnames.
		this.$result.find(".list-row-checkbox").each((_, el) => {
			const $checkbox = $(el);
			const docname = this.get_checkbox_docname($checkbox);
			$checkbox.prop("checked", docname && this.checked_docnames.has(docname));
		});
		this.on_row_checked();
	}

	on_row_checked() {
		this.$list_head_subject = this.$result.find("header .list-header-subject");
		this.$checkbox_actions = this.$result.find("header .checkbox-actions");

		// checked_docnames = full selection across all rows; $checks = only what's in the DOM right now.
		const checked_count = this.checked_docnames.size;
		this.$checks = this.$result.find(".list-row-checkbox:checked");

		this.$list_head_subject.toggle(checked_count === 0);
		this.$checkbox_actions.toggle(checked_count > 0);

		if (checked_count === 0) {
			this.$list_head_subject.find(".list-check-all").prop("checked", false);
		} else {
			this.$checkbox_actions
				.find(".list-header-meta")
				.html(__("{0} items selected", [checked_count]));
			this.$checkbox_actions.show();
			this.$list_head_subject.hide();
		}
		this.update_checkbox();
		this.grouped_rows?.sync_group_checks();
		this.toggle_actions_menu_button(checked_count > 0);
		if (checked_count > 0) {
			this.debounced_toggle_workflow_actions();
		}
	}

	get_checked_items(only_docnames) {
		// Read from Set, not DOM — selected rows may be off-screen in virtual mode.
		const docnames = Array.from(this.checked_docnames);

		if (only_docnames) return docnames;

		return this.data.filter((d) => this.checked_docnames.has(cstr(d.name)));
	}

	clear_checked_items() {
		this.checked_docnames.clear();
		this.grouped_rows?.unselect_all();
		this.$result.find(".list-row-checkbox").prop("checked", false);
		this.on_row_checked();
	}

	save_view_user_settings(obj) {
		return frappe.model.user_settings.save(this.doctype, this.view_name, obj);
	}

	/** Grouped once the grouping bundle is in. */
	get grouped() {
		return Boolean(this.grouping && this.grouped_rows) && this.view_name === "List";
	}

	/** Group the list, or ungroup it with null. The Default layout keeps it with its filters and sort. */
	set_grouping(grouping) {
		if (!this.use_grouping(grouping)) return Promise.resolve();
		this.last_args = null;
		// the throttled refresh can start up to a second later: show it is loading now
		this.freeze(true);
		return this.refresh();
	}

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
	}

	get_result_count() {
		if (!this.grouped) return super.get_result_count();
		// every row has no value: the list shows until the empty group's count comes
		return this.grouped_rows.groups.length || Number(this.grouped_rows.empty_pending);
	}

	/** A saved grouping, less the fields the list can't be grouped by any more; null if none is left. */
	valid_grouping(grouping) {
		if (!grouping?.levels?.length) return null;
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
	}

	/** Select and Link fields (less hidden, masked and virtual ones), Assigned To and Created By. */
	static get_groupable_fields(doctype) {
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
					ListView.can_read_field(doctype, df)
			)
			.map((df) => ({
				fieldname: df.fieldname,
				label: label(df.fieldname),
				icon:
					df.fieldtype === "Link" && df.options === "User"
						? "user-round"
						: icons[df.fieldtype],
				has_options: Boolean(ListView.get_option_values(df)),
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
	}

	/** The options of a Select field; null for a field with many values or none listed. */
	static get_option_values(df) {
		const options =
			df?.fieldtype === "Select" && (df.options || "").split("\n").filter(Boolean);
		return options?.length ? options : null;
	}

	/** Whether the user may see the field's values: its permission level, and not masked. */
	static can_read_field(doctype, df) {
		const masked = frappe.get_meta(doctype).masked_fields || [];
		return frappe.perm.has_perm(doctype, df.permlevel) && !masked.includes(df.fieldname);
	}

	setup_sort_selector() {
		super.setup_sort_selector();
		this.setup_group_button();
	}

	setup_group_button() {
		if (this.view_name !== "List" || !this.sort_selector || this.meta.is_virtual) return;

		this.$group_button = frappe.ui.button({ icon: "list-tree", label: __("Group") });
		this.$group_button.find(".es-button__label").addClass("truncate max-sm:hidden");
		this.$group_button.append('<span class="list-group-count hidden"></span>');
		this.$group_x_button = frappe.ui.button({
			icon: "x",
			tooltip: __("Remove grouping"),
			css_class: "border-s rounded-ss-none rounded-es-none hidden",
			onclick: () => {
				// this button hides: the Group button keeps the keyboard's place
				this.$group_button.trigger("focus");
				return this.set_grouping(null);
			},
		});
		$('<div class="list-group-selector flex items-center"></div>')
			.append(this.$group_button, this.$group_x_button)
			.insertBefore(this.sort_selector.wrapper);

		const popover = new frappe.ui.Popover({
			trigger: this.$group_button,
			content: () =>
				this.make_group_editor({
					// as Filter's: opened mid enter-animation, the list lines up with a panel still scaling in
					on_ready: (editor) => {
						if (!popover.is_open) return;
						let done = false;
						const open = () => {
							if (done || !popover.is_open) return;
							done = true;
							editor.open_start();
						};
						popover.panel.addEventListener("animationend", open, { once: true });
						setTimeout(open, 200);
					},
				}),
			align: "end",
			css_class: "group-editor-popover",
		});
		popover.trigger_el.removeEventListener("click", popover.ontriggerclick);
		this.$group_button[0].addEventListener("click", (e) => {
			e.preventDefault();
			frappe.is_mobile() ? this.open_group_sheet() : popover.toggle();
		});
		this.$group_button.one("pointerenter focus", () => frappe.views.ListView.load_grouping());
		this.update_group_button();
	}

	update_group_button() {
		if (!this.$group_button) return;
		const label = this.get_grouping_label();
		this.$group_button.find(".es-button__label").text(label || __("Group"));
		// a phone hides the label: the level count shows it is grouped
		const levels = this.grouping?.levels.length || 0;
		this.$group_button.find(".list-group-count").text(levels).toggleClass("hidden", !levels);
		this.$group_button.attr("aria-label", label ? __("Grouped by {0}", [label]) : __("Group"));
		this.$group_button.attr("title", label ? __("Grouped by {0}", [label]) : null);
		// a phone removes the grouping from the Group sheet: the toolbar has no room for the ×
		const with_x = Boolean(label) && !frappe.is_mobile();
		this.$group_button.toggleClass("rounded-se-none rounded-ee-none", with_x);
		this.$group_x_button.toggleClass("hidden", !with_x);
	}

	/** "Status", "Territory › Status" or "Territory + 2 more". */
	get_grouping_label() {
		const labels = (this.grouping?.levels || []).map(({ fieldname }) =>
			frappe.meta.get_translated_label(this.doctype, fieldname)
		);
		if (labels.length > 2) return __("{0} + {1} more", [labels[0], labels.length - 1]);
		if (labels.length === 2) return __("{0} › {1}", labels);
		return labels[0] || "";
	}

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
	}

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
	}

	static load_grouping() {
		return frappe.require("list_grouping.bundle.js");
	}

	on_update() {}

	update_url_with_filters() {
		if (frappe.get_route_str() == this.page_name && !this.report_name) {
			// only update URL if the route still matches current page.
			// do not update if current list is a "saved report".
			window.history.replaceState(null, null, this.get_url_with_filters());
		}
	}

	get_url_with_filters() {
		let search_params = this.get_search_params();

		let full_url = window.location.href.replace(window.location.search, "");
		if (search_params.size) {
			full_url += "?" + search_params.toString();
		}
		return full_url;
	}

	get_search_params() {
		let search_params = new URLSearchParams();
		this.get_filters_for_args().forEach((filter) => {
			const doctype = filter[0];
			const field = filter[1];
			const operator = filter[2];
			const value = filter[3];

			const query_key = doctype === this.doctype ? field : `${doctype}.${field}`;
			const query_value = operator === "=" ? value : JSON.stringify([operator, value]);

			search_params.append(query_key, query_value);
		});

		return search_params;
	}

	get_menu_items() {
		const doctype = this.doctype;
		const items = [];
		const permissions = __("Permissions");
		const customize = __("Customize");
		const list_view = __("List View");

		items.push({
			label: __("Customize Quick Filters", null, "Customize qucik filters of List View"),
			action: () => {
				this.make_group_by_fields_modal();
			},
			standard: true,
			class: "hidden-xs",
			group: list_view,
		});

		if (frappe.user.has_role("System Manager")) {
			if (this.get_view_settings) {
				items.push(this.get_view_settings());
			}
		}

		if (
			frappe.model.can_create("Custom Field") &&
			frappe.model.can_create("Property Setter") &&
			!frappe.model.core_doctypes_list.includes(doctype)
		) {
			items.push({
				label: __("Settings - {0}", [__(doctype)]),
				action: () => {
					// The DocType Settings feature ships as its own on-demand bundle
					// (kept out of desk.bundle.js), so load it before opening.
					frappe.require("doctype_settings.bundle.js", () => {
						frappe.doctype_settings.open(doctype);
					});
				},
				standard: true,
				group: customize,
			});

			items.push({
				label: __("Customize", null, "Button in list view menu"),
				action: () => {
					if (!this.meta) return;
					if (this.meta.custom) {
						frappe.set_route("form", "doctype", doctype);
					} else if (!this.meta.custom) {
						frappe.set_route("form", "customize-form", {
							doc_type: doctype,
						});
					}
				},
				standard: true,
				shortcut: "Ctrl+Y",
				group: customize,
			});
		}

		if (frappe.user.has_role("System Manager") && frappe.boot.developer_mode) {
			// edit doctype
			items.push({
				label: __("Edit DocType", null, "Button in list view menu"),
				action: () => frappe.set_route("form", "doctype", doctype),
				standard: true,
				group: customize,
			});
		}

		if (frappe.user_roles.includes("System Manager")) {
			items.push({
				label: __("User Permissions", null, "Button in list view menu"),
				action: () =>
					frappe.set_route("list", "user-permission", {
						allow: doctype,
					}),
				standard: true,
				group: permissions,
			});
		}

		if (frappe.user_roles.includes("System Manager")) {
			items.push({
				label: __("Role Permissions Manager", null, "Button in list view menu"),
				action: () => frappe.set_route("permission-manager", doctype),
				standard: true,
				group: permissions,
			});
		}

		return items;
	}

	make_group_by_fields_modal() {
		let d = new frappe.ui.Dialog({
			title: __("Select Filters"),
			fields: this.get_group_by_dropdown_fields(),
		});

		d.set_primary_action(__("Save"), ({ group_by_fields }) => {
			frappe.model.user_settings.save(
				this.doctype,
				"group_by_fields",
				group_by_fields || null
			);
			this.group_by_fields = group_by_fields
				? ["assigned_to", "owner", ...group_by_fields]
				: ["assigned_to", "owner"];
			d.hide();

			frappe.msgprint(__("Saving Changes..."));
			setTimeout(() => {
				location.reload();
			}, 1500);
		});

		d.$body.prepend(`
			<div class="filters-search">
				<input type="text"
					placeholder="${__("Search")}"
					data-element="search" class="form-control input-xs">
			</div>
		`);

		frappe.utils.setup_search(d.$body, ".unit-checkbox", ".label-area");
		d.show();
	}

	get_group_by_dropdown_fields() {
		let group_by_fields = [];
		let default_fields = frappe.get_user_settings(this.doctype)?.group_by_fields || [];

		let fields = this.meta.fields.filter((f) =>
			["Select", "Link", "Data", "Int", "Check"].includes(f.fieldtype)
		);

		let default_fields_dict = [
			{
				label: "Assigned To",
				fieldname: "assigned_to",
			},
			{
				label: "Created By",
				fieldname: "owner",
			},
			{
				label: "Tags",
				fieldname: "tags",
			},
		];
		if (!this.meta.is_virtual) fields = fields.concat(default_fields_dict);

		group_by_fields.push({
			label: __(this.doctype),
			fieldname: "group_by_fields",
			fieldtype: "MultiCheck",
			columns: 2,
			options: fields.map((df) => ({
				label: __(df.label, null, df.parent),
				value: df.fieldname,
				checked: default_fields.includes(df.fieldname),
			})),
		});
		return group_by_fields;
	}

	get_view_settings() {
		return {
			label: __("List Settings", null, "Button in list view menu"),
			action: () => this.show_list_settings(),
			standard: true,
			group: __("List View"),
		};
	}

	show_list_settings() {
		frappe.model.with_doctype(this.doctype, () => {
			new ListSettings({
				listview: this,
				doctype: this.doctype,
				settings: this.list_view_settings,
				meta: frappe.get_meta(this.doctype),
			});
		});
	}

	get_workflow_action_menu_items() {
		const workflow_actions = [];
		const me = this;

		if (frappe.model.has_workflow(this.doctype)) {
			const actions = frappe.workflow.get_all_transition_actions(this.doctype);
			actions.forEach((action) => {
				workflow_actions.push({
					label: __(action),
					icon: "circle-arrow-right",
					name: action,
					action: () => {
						me.disable_list_update = true;
						frappe
							.xcall("frappe.model.workflow.bulk_workflow_approval", {
								docnames: this.get_checked_items(true),
								doctype: this.doctype,
								action: action,
							})
							.finally(() => {
								me.disable_list_update = false;
							});
					},
					is_workflow_action: true,
				});
			});
		}
		return workflow_actions;
	}

	toggle_workflow_actions() {
		if (!frappe.model.has_workflow(this.doctype)) return;

		Object.keys(this.workflow_action_items).forEach((key) => {
			this.workflow_action_items[key].addClass("disabled");
		});
		const checked_items = this.get_checked_items();
		// the debounced call can land after a quick select-then-deselect
		if (!checked_items.length) return;

		return frappe
			.xcall("frappe.model.workflow.get_common_transition_actions", {
				docs: checked_items,
				doctype: this.doctype,
			})
			.then((actions) => {
				Object.keys(this.workflow_action_items).forEach((key) => {
					const $link = this.workflow_action_items[key];
					const $item = $link?.closest("li");
					$link?.removeClass("disabled");
					$link?.toggle(actions.includes(key));
					$item?.toggle(actions.includes(key));
				});
			});
	}

	get_actions_menu_items() {
		const doctype = this.doctype;
		const actions_menu_items = [];
		const bulk_operations = new BulkOperations({ doctype: this.doctype });

		const is_field_editable = (field_doc) => {
			return (
				field_doc.fieldname &&
				frappe.model.is_value_type(field_doc) &&
				field_doc.fieldtype !== "Read Only" &&
				!field_doc.hidden &&
				!field_doc.read_only &&
				!field_doc.is_virtual
			);
		};

		const has_editable_fields = (doctype) => {
			return frappe.meta
				.get_docfields(doctype)
				.some((field_doc) => is_field_editable(field_doc));
		};

		const has_submit_permission = (doctype) => {
			return frappe.perm.has_perm(doctype, 0, "submit");
		};

		const is_bulk_edit_allowed = (doctype) => {
			// Check settings if there is a workflow defined, otherwise directly allow
			if (frappe.model.has_workflow(doctype)) {
				return !!this.list_view_settings?.allow_edit;
			}
			return true;
		};

		// utility
		const bulk_assignment = () => {
			return {
				label: __("Assign To", null, "Button in list view actions menu"),
				icon: "user-plus",
				action: () => {
					this.disable_list_update = true;
					bulk_operations.assign(this.get_checked_items(true), () => {
						this.disable_list_update = false;
						this.refresh();
					});
				},
				standard: true,
			};
		};

		const bulk_assignment_clear = () => {
			return {
				label: __("Clear Assignment", null, "Button in list view actions menu"),
				icon: "user-minus",
				action: () => {
					frappe.confirm(__("Are you sure you want to clear the assignments?"), () => {
						this.disable_list_update = true;
						bulk_operations.clear_assignment(this.get_checked_items(true), () => {
							this.disable_list_update = false;
							this.refresh();
						});
					});
				},
				standard: true,
			};
		};

		const bulk_assignment_rule = () => {
			return {
				label: __("Apply Assignment Rule", null, "Button in list view actions menu"),
				icon: "user-cog",
				action: () => {
					this.disable_list_update = true;
					bulk_operations.apply_assignment_rule(
						this.get_checked_items(true),
						(queued) => {
							this.disable_list_update = false;
							if (queued) this.clear_checked_items();
							this.refresh();
						}
					);
				},
				standard: true,
			};
		};

		const bulk_add_tags = () => {
			return {
				label: __("Add Tags", null, "Button in list view actions menu"),
				icon: "tag",
				action: () => {
					this.disable_list_update = true;
					bulk_operations.add_tags(this.get_checked_items(true), () => {
						this.disable_list_update = false;
						frappe.tags.reset_colors();
						this.refresh();
					});
				},
				standard: true,
			};
		};

		const bulk_printing = () => {
			return {
				label: __("Print", null, "Button in list view actions menu"),
				icon: "printer",
				action: () => bulk_operations.print(this.get_checked_items()),
				standard: true,
			};
		};

		const bulk_delete = () => {
			return {
				label: __("Delete", null, "Button in list view actions menu"),
				icon: "trash-2",
				theme: "red",
				action: () => {
					const docnames = this.get_checked_items(true).map((docname) =>
						docname.toString()
					);
					let message = __(
						"Delete {0} item permanently?",
						[docnames.length],
						"Title of confirmation dialog"
					);
					if (docnames.length > 1) {
						message = __(
							"Delete {0} items permanently?",
							[docnames.length],
							"Title of confirmation dialog"
						);
					}
					// destructive: red primary via frappe.warn
					frappe.warn(
						__("Confirm"),
						message,
						() => {
							this.disable_list_update = true;
							bulk_operations.delete(docnames, () => {
								this.disable_list_update = false;
								this.clear_checked_items();
								this.refresh();
							});
						},
						__("Delete")
					);
				},
				standard: true,
			};
		};

		const bulk_cancel = () => {
			return {
				label: __("Cancel", null, "Button in list view actions menu"),
				icon: "circle-x",
				action: () => {
					const docnames = this.get_checked_items(true);
					if (docnames.length > 0) {
						// destructive: red primary via frappe.warn
						frappe.warn(
							__("Confirm"),
							__(
								"Cancel {0} documents?",
								[docnames.length],
								"Title of confirmation dialog"
							),
							() => {
								this.disable_list_update = true;
								bulk_operations.submit_or_cancel(docnames, "cancel", (queued) => {
									this.disable_list_update = false;
									if (queued) this.clear_checked_items();
									this.refresh();
								});
							},
							__("Yes"),
							false,
							__("No")
						);
					}
				},
				standard: true,
			};
		};

		const bulk_submit = () => {
			return {
				label: __("Submit", null, "Button in list view actions menu"),
				icon: "circle-check",
				action: () => {
					const docnames = this.get_checked_items(true);
					if (docnames.length > 0) {
						frappe.confirm(
							__(
								"Submit {0} documents?",
								[docnames.length],
								"Title of confirmation dialog"
							),
							() => {
								this.disable_list_update = true;
								bulk_operations.submit_or_cancel(docnames, "submit", (queued) => {
									this.disable_list_update = false;
									if (queued) this.clear_checked_items();
									this.refresh();
								});
							}
						);
					}
				},
				standard: true,
			};
		};

		const bulk_edit = () => {
			return {
				label: __("Edit", null, "Button in list view actions menu"),
				icon: "pencil",
				action: () => {
					let field_mappings = {};

					frappe.meta.get_docfields(doctype).forEach((field_doc) => {
						if (is_field_editable(field_doc)) {
							const field_key = `${field_doc.label} (${doctype})`;
							field_mappings[field_key] = Object.assign({}, field_doc, {
								is_child_field: false,
								translated_label: `${__(field_doc.label, null, doctype)} (${__(
									doctype
								)})`,
							});
						}

						// Add child table fields for Table fieldtype
						if (field_doc.fieldtype === "Table" && field_doc.options) {
							const child_doctype = field_doc.options;
							const child_fields = frappe.meta.get_docfields(child_doctype);

							child_fields.forEach((child_field) => {
								if (is_field_editable(child_field)) {
									const field_key = `${child_field.label} (${field_doc.label})`;
									field_mappings[field_key] = Object.assign({}, child_field, {
										is_child_field: true,
										child_doctype: child_doctype,
										parent_table_field: field_doc.fieldname,
										translated_label: `${__(
											child_field.label,
											null,
											child_doctype
										)} (${__(field_doc.label, null, doctype)})`,
									});
								}
							});
						}
					});

					this.disable_list_update = true;
					bulk_operations.edit(
						this.get_checked_items(true),
						field_mappings,
						(queued) => {
							this.disable_list_update = false;
							if (queued) this.clear_checked_items();
							this.refresh();
						}
					);
				},
				standard: true,
			};
		};

		const bulk_export = () => {
			return {
				label: __("Export", null, "Button in list view actions menu"),
				icon: "download",
				action: () => {
					const docnames = this.get_checked_items(true);

					bulk_operations.export(doctype, docnames);
				},
				standard: true,
			};
		};

		const copy_to_clipboard = () => {
			return {
				label: __("Copy to Clipboard"),
				icon: "copy",
				action: () => {
					const selected_items = this.get_checked_items();
					if (selected_items.length === 0) {
						frappe.show_alert({
							message: __("No rows selected"),
							indicator: "orange",
						});
						return;
					}

					let columns;
					if (
						this.columns &&
						this.columns.length &&
						(this.columns[0].docfield || this.columns[0].type == "Status")
					) {
						// Report View - has columns with docfield property
						columns = this.columns.map((col) => ({
							fieldname: col.id || col.field,
							label: col.content || col.name,
							docfield: col.docfield, // Keep the docfield for link field processing
						}));
					} else if (this.columns && this.columns.length && this.columns[0].type) {
						// List View - has columns with type and df properties
						columns = this.columns
							.filter((col) => {
								// Include columns with df.fieldname, or Subject/Status types
								return (
									(col.df && col.df.fieldname) ||
									col.type === "Subject" ||
									col.type === "Status"
								);
							})
							.map((col) => {
								if (col.type === "Subject") {
									return {
										fieldname: col.df?.fieldname || "name",
										label: __(col.df?.label || "ID"),
										type: "Subject",
									};
								} else if (col.type === "Status") {
									return {
										fieldname: "status",
										label: __("Status"),
										type: "Status",
									};
								} else {
									return {
										fieldname: col.df.fieldname,
										label: __(col.df.label || col.df.fieldname),
										type: col.type,
									};
								}
							});
					}

					// Prepare data for clipboard
					const headers = columns.map((col) => col.label).join("\t");
					const rows = selected_items.map((item) => {
						return columns
							.map((col) => {
								let value;
								const df = col.df || col.docfield; // Check if this is a Status column (by type) or docstatus field (in Report view)
								if (col.type === "Status" || col.fieldname === "docstatus") {
									// For Status columns, get the indicator text
									const indicator = frappe.get_indicator(item, this.doctype);
									if (indicator && indicator.length > 0) {
										value = indicator[0];
									} else {
										// Fallback to status field
										value = item.status || "";
									}
								} else {
									// Check if this is a link field with title field
									const link_title_fieldname =
										this.link_field_title_fields?.[col.fieldname];
									if (link_title_fieldname) {
										// List view: Use the title field value if available
										value =
											item[col.fieldname + "_" + link_title_fieldname] ||
											item[col.fieldname];
									} else if (
										df &&
										df.fieldtype === "Link" &&
										df.options &&
										item[col.fieldname]
									) {
										// For Link fields, try to get the title
										// First check if the doctype has show_title_field_in_link enabled
										if (
											frappe.boot.link_title_doctypes?.includes(df.options)
										) {
											// Try to get from cache
											let link_title = frappe.utils.get_link_title(
												df.options,
												item[col.fieldname]
											);
											value = link_title || item[col.fieldname];
										} else {
											value = item[col.fieldname];
										}
									} else {
										value = item[col.fieldname];
									}
								}
								// Handle null or undefined values
								if (value == null) return "";
								// Convert to string and remove HTML tags if any
								return String(value).replace(/<[^>]*>/g, "");
							})
							.join("\t");
					});
					const clipboard_data = [headers, ...rows].join("\n"); // Copy to clipboard
					const message = __("Copied {0} {1} to clipboard", [
						selected_items.length,
						selected_items.length === 1 ? __("row") : __("rows"),
					]);
					frappe.utils.copy_to_clipboard(clipboard_data, message);
				},
				standard: true,
			};
		};

		// Copy to clipboard
		actions_menu_items.push(copy_to_clipboard());

		if (!frappe.boot.desk_settings?.bulk_actions) return actions_menu_items;

		// bulk edit
		if (has_editable_fields(doctype) && is_bulk_edit_allowed(doctype)) {
			actions_menu_items.push(bulk_edit());
		}

		if (frappe.model.can_export(doctype)) {
			actions_menu_items.push(bulk_export());
		}

		// bulk assignment
		actions_menu_items.push(bulk_assignment());

		actions_menu_items.push(bulk_assignment_clear());

		actions_menu_items.push(bulk_assignment_rule());

		actions_menu_items.push(bulk_add_tags());

		// bulk printing
		if (frappe.model.can_print(doctype)) {
			actions_menu_items.push(bulk_printing());
		}

		// bulk submit
		if (
			frappe.model.is_submittable(doctype) &&
			has_submit_permission(doctype) &&
			!frappe.model.has_workflow(doctype)
		) {
			actions_menu_items.push(bulk_submit());
		}

		// bulk cancel
		if (frappe.model.can_cancel(doctype) && !frappe.model.has_workflow(doctype)) {
			actions_menu_items.push(bulk_cancel());
		}

		// bulk delete
		if (frappe.model.can_delete(doctype) && is_bulk_edit_allowed(doctype)) {
			actions_menu_items.push(bulk_delete());
		}

		return actions_menu_items;
	}

	parse_filters_from_route_options() {
		const filters = [];

		let params = new URLSearchParams(window.location.search);
		if (!params.toString() && frappe.route_options) {
			params = new Map(Object.entries(frappe.route_options));
		}

		// a plain value can look like a list too, e.g. "[A]"
		const parse_list = (text) => {
			try {
				return JSON.parse(text);
			} catch {
				return text;
			}
		};

		params.forEach((value, field) => {
			let doctype = null;

			let value_array;
			if (
				Array.isArray(value) &&
				!Array.isArray(value[0]) &&
				value[0].startsWith("[") &&
				value[0].endsWith("]")
			) {
				value_array = [];
				for (var i = 0; i < value.length; i++) {
					value_array.push(parse_list(value[i]));
				}
			} else if (typeof value === "string" && value.startsWith("[") && value.endsWith("]")) {
				value = parse_list(value);
			}

			// if `Child DocType.fieldname`
			if (field.includes(".")) {
				doctype = field.split(".")[0];
				field = field.split(".")[1];
			}

			// find the table in which the key exists
			// for example the filter could be {"item_code": "X"}
			// where item_code is in the child table.

			// we can search all tables for mapping the doctype
			if (!doctype) {
				doctype = frappe.meta.get_doctype_for_field(this.doctype, field);
			}

			if (doctype) {
				if (value_array) {
					for (var j = 0; j < value_array.length; j++) {
						if (Array.isArray(value_array[j])) {
							filters.push([doctype, field, value_array[j][0], value_array[j][1]]);
						} else {
							filters.push([doctype, field, "=", value_array[j]]);
						}
					}
				} else if (Array.isArray(value) && Array.isArray(value[0])) {
					value.forEach((val) => {
						filters.push([doctype, field, val[0], val[1]]);
					});
				} else if (Array.isArray(value)) {
					filters.push([doctype, field, value[0], value[1]]);
				} else {
					filters.push([doctype, field, "=", value]);
				}
			}
		});

		return filters;
	}
};

frappe.get_list_view = (doctype) => {
	let route = `List/${doctype}/List`;
	return frappe.views.list_view[route];
};

class ElementFactory {
	/* Pre-create templates for HTML Elements on initialization and provide them
	via the get_xxx_element methods. */
	constructor(doctype) {
		this.templates = {
			checkbox: this.create_checkbox_element(doctype),
			checkboxspan: this.create_checkboxspan_element(),
			link: this.create_link_element(doctype),
			like: this.create_like_element(doctype),
		};
	}

	create_checkbox_element(doctype) {
		const checkbox = document.createElement("input");
		checkbox.classList.add("list-row-checkbox");
		checkbox.type = "checkbox";
		checkbox.dataset.doctype = doctype;
		return checkbox;
	}

	create_link_element(doctype) {
		const link = document.createElement("a");
		link.classList.add("ellipsis");
		link.dataset.doctype = doctype;

		return link;
	}

	create_checkboxspan_element() {
		const checkboxspan = document.createElement("span");
		checkboxspan.classList.add("level-item", "select-like");

		return checkboxspan;
	}

	create_like_element(doctype) {
		const like = document.createElement("span");
		like.classList.add("like-action");
		like.innerHTML = `<svg class="icon icon-sm like-icon"><use href="#icon-heart"></use></svg>`;
		like.dataset.doctype = doctype;

		return like;
	}

	get_checkbox_element(name, label) {
		const checkbox = this.templates.checkbox.cloneNode(true);
		checkbox.dataset.name = name;
		checkbox.setAttribute("aria-label", __("Select {0}", [strip_html(String(label || name))]));
		return checkbox;
	}

	get_checkboxspan_element() {
		return this.templates.checkboxspan.cloneNode(true);
	}

	get_link_element(name, href, text) {
		const link = this.templates.link.cloneNode(true);
		link.dataset.name = name;
		link.href = href;
		link.title = text;
		link.textContent = text;

		return link;
	}

	get_like_element(name, liked, liked_by, title) {
		const like = this.templates.like.cloneNode(true);
		like.dataset.name = name;

		const heart_classes = liked ? ["liked-by", "liked"] : ["not-liked"];
		like.classList.add(...heart_classes);

		like.setAttribute("data-liked-by", liked_by || "[]");
		like.setAttribute("title", title);

		return like;
	}
}

/** Lazy-load virtualization helpers only when a list has 2000+ rows. */
let list_view_virtualization_load_promise = null;

function reset_list_virtualization_load_promise() {
	list_view_virtualization_load_promise = null;
}

function ensure_list_virtualization_loaded() {
	if (frappe.views.ListView.prototype.render_virtual_rows) {
		return Promise.resolve();
	}

	if (!list_view_virtualization_load_promise) {
		list_view_virtualization_load_promise = new Promise((resolve, reject) => {
			frappe.require("list_view_virtualization.bundle.js", () => {
				if (frappe.views.ListView.prototype.render_virtual_rows) {
					resolve();
					return;
				}

				reset_list_virtualization_load_promise();
				reject(new Error("Failed to load list view virtualization bundle"));
			});
		}).catch((err) => {
			// Always clear the cached promise so a failed load does not block later renders.
			reset_list_virtualization_load_promise();
			throw err;
		});
	}

	return list_view_virtualization_load_promise;
}
