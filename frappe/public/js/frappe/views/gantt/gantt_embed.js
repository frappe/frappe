frappe.provide("frappe.views");

// its zoom, columns and grouping, apart from the Gantt view's
const SETTINGS_KEY = "Gantt Embed";

/**
 * A Gantt chart shown inside another page's element, with the same timeline, footer and side
 * panel as the Gantt view. The host page brings its own toolbar: this adds no title, filter bar
 * or Group button, and leaves the route, the URL and the Gantt view's settings alone.
 *
 *   await frappe.require(["gantt.bundle.js", "gantt.bundle.css"]);
 *   const gantt = new frappe.views.GanttEmbed({
 *     container: frm.fields_dict.tasks_gantt.wrapper,
 *     doctype: "Task",
 *     filters: [["Task", "project", "=", "PROJ-0014"]], // always applied
 *     on_open: (name) => {}, // optional: instead of the side panel and the full form
 *     on_add: (values) => {}, // optional: instead of frappe.new_doc
 *     on_filter: () => {}, // optional: the "more in these dates" row's Filter button
 *   });
 *   await gantt.ready;
 *   gantt.set_filters([["Task", "subject", "like", "%design%"]]); // replaces the last set
 *   gantt.set_group_by("status"); // a field from GanttView.get_groupable_fields, or null
 *   new frappe.ui.Popover({ trigger, content: () => gantt.footer_settings() });
 *   gantt.refresh();
 *   gantt.destroy();
 *
 * The container must have a height: the chart fills it. Realtime updates are not followed,
 * so the host refreshes the chart after the changes it makes.
 */
frappe.views.GanttEmbed = class GanttEmbed extends frappe.views.GanttView {
	constructor({ container, doctype, filters, on_open, on_add, on_filter }) {
		const parent = $('<div class="gantt-embed">').appendTo(container)[0];
		// the view builds into a page; the desk keeps the host's page as the one for this route
		const route = frappe.get_route_str();
		const host_page = frappe.ui.pages[route];
		parent.page = new frappe.ui.Page({ parent, single_column: true });
		frappe.ui.pages[route] = host_page;
		super({
			doctype,
			parent,
			fixed_filters: filters || [],
			extra_filters: [],
			on_open,
			on_add,
			on_filter,
			hide_filters: true,
			hide_sort_selector: true,
			hide_page_form: true,
		});
	}

	show() {
		this.ready = super.show().catch((error) => {
			if (!this.destroyed) throw error;
		});
		return this.ready;
	}

	/** Startup stops at its next step once the host has removed the chart. */
	stop_if_destroyed() {
		if (this.destroyed) throw new Error("GanttEmbed was destroyed");
	}

	setup_defaults() {
		return super.setup_defaults().then(() => {
			this.stop_if_destroyed();
			// not a route: the list's checks for "still on this page" never match it
			this.page_name = null;
		});
	}

	render() {
		if (!this.destroyed) super.render();
	}

	/** Dependencies show until the user turns them off. */
	get view_user_settings() {
		return { gantt_show_links: 1, ...this.user_settings[SETTINGS_KEY] };
	}

	save_view_user_settings(obj) {
		return frappe.model.user_settings.save(this.doctype, SETTINGS_KEY, obj);
	}

	get show_saved_layout_menu() {
		return false;
	}

	/** None until the user picks some in the host page's settings. */
	get default_footer_items() {
		return [];
	}

	missing_text() {
		return "";
	}

	check_permissions() {
		this.stop_if_destroyed();
		if (!this.has_permissions()) {
			frappe.throw(__("Not permitted to view {0}", [__(this.doctype)]));
		}
	}

	show_skeleton() {}
	hide_skeleton() {}
	setup_page_head() {}
	setup_view_menu() {}
	hide_sidebar() {}
	before_render() {}
	update_url_with_filters() {}

	setup_realtime_updates() {
		this.pending_document_refreshes = [];
	}

	setup_resize_handler() {
		this.resize_observer = new ResizeObserver(() => this.timeline && this.set_result_height());
		this.resize_observer.observe(this.parent);
	}

	/** The rows fill the container, above the footer. */
	set_result_height() {
		if (!this.$page.is(":visible")) return;
		const container = this.$result.parent(".result-container")[0];
		const top =
			container.getBoundingClientRect().top - this.parent.getBoundingClientRect().top;
		const footer = this.$paging_area[0].offsetHeight;
		container.style.height = `${Math.max(0, this.parent.clientHeight - top - footer)}px`;
		this.$result.css("height", "100%");
	}

	get_filters_for_args() {
		return [...this.fixed_filters, ...this.extra_filters];
	}

	/** Filters on top of the fixed ones, e.g. from the host's search box. */
	set_filters(filters) {
		this.extra_filters = filters || [];
		return this.ready.then(() => !this.destroyed && this.refresh_now());
	}

	set_group_by(fieldname) {
		return this.ready.then(() => {
			if (this.destroyed) return;
			return this.set_grouping(fieldname ? { levels: [{ fieldname }] } : null);
		});
	}

	open_filters() {
		this.on_filter?.();
	}

	/** With `on_open`, a picked document opens there instead of in the side panel. */
	show_task(task, opts) {
		if (!this.on_open) return super.show_task(task, opts);
		this.side_panel.close();
		this.timeline.set_selected(task.id);
		opts?.on_show?.();
		this.open_form(task);
	}

	open_form(task) {
		if (!this.on_open) return super.open_form(task);
		// a double click opens it on its first click too
		const now = Date.now();
		if (this.last_opened?.id === task.id && now - this.last_opened.at < 500) return;
		this.last_opened = { id: task.id, at: now };
		this.on_open(task.id);
	}

	/** Filled from the fixed "=" filters, as the list fills a new document from its own. */
	make_new_doc(values = {}) {
		const fixed = {};
		for (const [doctype, fieldname, operator, value] of this.fixed_filters) {
			if (doctype === this.doctype && operator === "=") fixed[fieldname] = value;
		}
		values = { ...fixed, ...values };
		if (this.on_add) this.on_add(values);
		else frappe.new_doc(this.doctype, values);
	}

	destroy() {
		this.destroyed = true;
		clearInterval(this.refresh_interval);
		this.resize_observer?.disconnect();
		this.side_panel?.destroy();
		$(this.parent).remove();
	}
};
