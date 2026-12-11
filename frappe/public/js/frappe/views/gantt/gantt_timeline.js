frappe.provide("frappe.views");

const HOUR_WIDTH = 44;
const ZOOMS = {
	Hour: { day_width: HOUR_WIDTH * 24, upper: "day", lower: "hour" },
	Day: { day_width: 34, upper: "month", lower: "day" },
	Week: { day_width: 12, upper: "month", lower: "week" },
	Month: { day_width: 4, upper: "year", lower: "month" },
};
const TOOLTIP_PARTS = ".gantt-bar, .gantt-point, [data-tooltip]";
const MINUTES_PER_DAY = 1440;
// room for the month name to stay on screen while its first days scroll away
const UPPER_LABEL_ROOM = 130;
// browsers can't place things right further than this; Firefox stops first, at about 17.9 million
const MAX_WIDTH = 16000000;

/** The value's date and clock time, in UTC: every day has 24 hours there, also when the clocks change. */
export const wall_time = (value) =>
	typeof value === "string" ? moment.utc(value) : moment(value).utc(true);

// rows drawn above and below those on screen, so that scrolling doesn't reach their end
const ROW_BUFFER = 10;

// a longer bar moves by plain days: counting its working days takes too long
const MAX_COUNTED_DAYS = 3660;

const FOCUSABLE = [
	"gantt-name",
	"gantt-bar",
	"gantt-point",
	"gantt-edge",
	"gantt-filter",
	"gantt-toggle-all",
	"es-button",
];

/** What each colour on a Gantt means, in the order the colour key lists them. */
export const STATES = {
	late: { label: __("Late"), meaning: __("Past its end date and not done") },
	risk: { label: __("At risk"), meaning: __("Waits for a row that is late") },
	active: { label: __("In progress"), meaning: __("Its start has passed and it is not late") },
	planned: { label: __("Not started"), meaning: __("Starts later") },
	draft: { label: __("Draft"), meaning: __("Not submitted yet") },
	done: { label: __("Done"), meaning: __("Finished") },
	stopped: { label: __("Stopped"), meaning: __("Cancelled, stopped or on hold") },
};

frappe.views.gantt_states = STATES;

const DAY = { day: "numeric", month: "short" };
const TIME = { hour: "2-digit", minute: "2-digit", hourCycle: "h23" };
const formatters = {};

/** Dates in the user's language; in English, the day or the month comes first as in their dates. */
function formatter(options) {
	const key = JSON.stringify(options);
	if (!formatters[key]) {
		const language = frappe.boot.lang || "en";
		const month_first = frappe.datetime.get_user_date_fmt().startsWith("mm");
		const english = month_first ? "en-US" : "en-GB";
		options = { ...options, timeZone: "UTC", calendar: "gregory", numberingSystem: "latn" };
		try {
			const locale = language === "en" ? english : language;
			formatters[key] = new Intl.DateTimeFormat(locale, options);
		} catch {
			// not a language code the browser knows
			formatters[key] = new Intl.DateTimeFormat(english, options);
		}
	}
	return formatters[key];
}

/** The year too, when one of the dates is in another one. */
function with_year(options, ...dates) {
	const year = frappe.datetime.get_today().slice(0, 4);
	const other = dates.some((date) => date.format("YYYY") !== year);
	return other ? { ...options, year: "numeric" } : options;
}

/**
 * The Gantt view's timeline: a name column that stays on the left, a date header that stays
 * on top, one row per task with its bar, and a line for now.
 */
frappe.views.GanttTimeline = class GanttTimeline {
	/**
	 * @param {Object} opts
	 * @param {Element} opts.parent
	 * @param {Object[]} opts.tasks rows from GanttView.prepare_tasks
	 * @param {string} opts.zoom Hour, Day, Week or Month
	 * @param {boolean} opts.datetime the start field holds a time, so bars start and end inside a day
	 * @param {string} opts.column_label the name column's heading
	 * @param {function} [opts.on_open] double-click on a bar
	 * @param {function} [opts.on_add] adds a document, with the date (and the time, when the start
	 *   field has one) as a string; a click on an empty part of a row offers it
	 * @param {function} [opts.on_select] a click on a bar or a name, with its task and `{keyboard, on_show}`
	 * @param {function} [opts.get_rows] the rows when they are not only tasks: `{type: "group", key, open, count,
	 *   total, label_html}`, `{type: "task", task}` and `{type: "more", key, text}`; null for the tasks
	 * @param {function} [opts.get_empty] the element that shows when there are no rows
	 * @param {function} [opts.on_locked_drag] a drag of a bar whose dates can't change
	 * @param {function} [opts.on_toggle_group] a click on a group row, with its key
	 * @param {function} [opts.on_toggle_all] a click on the open-or-close-every-group button
	 * @param {function} [opts.on_filter] a click on Filter, in a row that says others are missing
	 * @param {function} [opts.on_late_draw] called after a draw that waited for a drag, or for the
	 *   timeline to show
	 * @param {function} [opts.on_end] called when the last row is near the screen
	 * @param {function} [opts.on_escape] Escape pressed inside the timeline
	 * @param {function} [opts.get_covered_width] how much of the right side something floats over
	 * @param {function} [opts.get_range] the loaded dates, as {from, to}: the timeline reaches a
	 *   screen further on each side so scrolling there can load more
	 * @param {function} [opts.on_visible] called with the dates on screen, as {from, to}, after a scroll
	 * @param {function} [opts.load_calendar] loads the calendar for (from, to); returns a promise
	 *   while it is loading, else null
	 * @param {function} [opts.on_change] a bar dragged to new dates: (task, {start, end}, warning),
	 *   each date only when it changed; a task can be dragged when it has `editable`, and its ends
	 *   when it also has `resizable`
	 * @param {string} [opts.resource] the field two rows can't share at the same time, like a
	 *   workstation
	 * @param {boolean} [opts.show_links] every link in a light line, not only the selected row's
	 * @param {function} [opts.find_task] (id) => a row that isn't drawn, which a row waits for
	 */
	static day_width(zoom) {
		return ZOOMS[zoom].day_width;
	}

	constructor(opts) {
		this.opts = opts;
		this.zoom = opts.zoom;
		this.selected_id = null;
		this.show_links = !!opts.show_links;
		this.make();
	}

	make() {
		this.wrapper = document.createElement("div");
		this.wrapper.className = "gantt-timeline";
		this.wrapper.classList.toggle("show-links", this.show_links);
		this.loading_el = document.createElement("div");
		this.loading_el.className = "gantt-loading";
		this.loading_el.hidden = true;
		this.rows_hint = frappe.ui.button({
			variant: "outline",
			css_class: "gantt-rows-hint",
			onclick: () => this.scroll_to_row(this.rows_hint_index, 0, "smooth"),
		})[0];
		this.rows_hint.hidden = true;
		this.opts.parent.replaceChildren(this.wrapper, this.loading_el, this.rows_hint);
		this.make_add_menu();
		this.make_tooltip();
		this.wrapper.addEventListener(
			"scroll",
			() => {
				this.on_scroll();
				if (this.drag?.moved) this.move_drag();
			},
			{ passive: true }
		);
		this.wrapper.addEventListener("click", (e) => this.on_click(e));
		this.wrapper.addEventListener("dblclick", (e) => this.on_double_click(e));
		this.wrapper.addEventListener("keydown", (e) => this.on_keydown(e));
		this.wrapper.addEventListener("pointerdown", (e) => this.on_pointerdown(e));
		new ResizeObserver(() => {
			this.tooltip.hide();
			if (this.render_waiting) this.render_late();
			else this.on_scroll();
		}).observe(this.wrapper);
	}

	make_add_menu() {
		this.add_menu = new frappe.ui.ContextMenu({
			// not the timeline, where a right click is for the browser's own menu
			target: document.createElement("div"),
			on_close: (reason) => {
				// for the press that closes it, which reaches the timeline next
				this.add_menu_closing = reason === "outside";
				setTimeout(() => (this.add_menu_closing = false));
			},
		});
	}

	/** A click by mistake opens only this menu, not a new document. */
	show_add_menu(e) {
		const x = e.clientX - e.target.closest(".gantt-lane").getBoundingClientRect().left;
		const by_hour = this.zoom === "Hour";
		const date = by_hour ? this.time_at(x).startOf("hour") : this.date_at(x);
		const value = date.format(this.opts.datetime ? "YYYY-MM-DD HH:mm:ss" : "YYYY-MM-DD");
		const when = by_hour ? this.format(value) : this.format_days(value, value);
		this.add_menu.set_options([
			{
				label: __("Add {0} on {1}", [this.opts.column_label, when]),
				icon: "plus",
				onclick: () => this.opts.on_add(value),
			},
		]);
		this.add_menu.open_at(e.clientX, e.clientY);
	}

	make_tooltip() {
		// a long bar's middle can be off screen, so the tooltip is at the pointer
		this.tooltip_anchor = document.createElement("div");
		this.tooltip_anchor.className = "gantt-tooltip-anchor";
		this.opts.parent.append(this.tooltip_anchor);
		this.tooltip = new frappe.ui.Tooltip(this.tooltip_anchor, { text_align: "start" });
		frappe.ui.Tooltip.delegate(this.wrapper, ".gantt-name > .ellipsis", {
			only_on_overflow: true,
		});
		this.wrapper.addEventListener("pointerover", (e) => this.on_pointerover(e));
		this.wrapper.addEventListener("pointermove", (e) => this.place_tooltip(e.clientX));
		this.wrapper.addEventListener("pointerleave", () => this.hide_tooltip());
		this.wrapper.addEventListener("pointerover", (e) => this.on_row_hover(e));
		this.wrapper.addEventListener("pointerleave", () => this.set_hovered(null));
		this.wrapper.addEventListener("focusin", (e) => this.on_focusin(e));
		this.wrapper.addEventListener("focusout", () => this.hide_tooltip());
		for (const event of ["pointerdown", "keydown", "scroll"]) {
			this.wrapper.addEventListener(event, () => this.tooltip.hide(), { passive: true });
		}
	}

	get is_hidden() {
		return !this.wrapper.clientWidth;
	}

	/** `keep_rows`: rows that load above the ones on screen don't push them away. */
	set_tasks(tasks, { keep_rows = false } = {}) {
		this.opts.tasks = tasks;
		this.render({ keep_scroll: true, keep_rows });
	}

	set_zoom(zoom) {
		this.cancel_drag();
		const left = this.wrapper.scrollLeft;
		// today's line stays where it is, or else the middle of the screen does
		const today_x = this.today_x() - left;
		const shows_today = today_x >= 0 && today_x <= this.view_width();
		const offset = shows_today ? today_x : this.view_width() / 2;
		const time = this.time_at(left + offset);
		this.zoom = zoom;
		this.render();
		const x = shows_today ? this.today_x() : this.x_of(time);
		this.wrapper.scrollTo({ left: Math.max(0, x - offset) });
	}

	time_at(x) {
		return this.origin.clone().add((x / this.day_width) * MINUTES_PER_DAY, "minutes");
	}

	/** `show`: the {date, where} to scroll to, as for `scroll_to`. */
	render({ keep_scroll = false, keep_rows = false, show = null } = {}) {
		// a drag needs its bar, and a hidden timeline has no width or scroll: it draws after that
		this.render_waiting = Boolean(this.drag) || this.is_hidden;
		keep_rows ||= this.keep_rows_waiting;
		this.keep_rows_waiting = this.render_waiting && keep_rows;
		if (this.render_waiting) return;
		this.hide_tooltip();
		const anchor = this.origin && this.time_at(this.wrapper.scrollLeft);
		const focused = this.focused_part();
		const top = this.wrapper.scrollTop;
		const kept = keep_rows && this.row_on_screen();
		this.rows =
			this.opts.get_rows?.() ||
			this.opts.tasks
				.filter((task) => task.start && !task.hidden)
				.map((task) => ({ type: "task", task }));
		this.grouped = this.rows.some((row) => row.type === "group");
		this.set_columns();
		this.tasks = this.rows.filter((row) => row.type === "task").map((row) => row.task);
		this.setup_rows();
		this.setup_scale();
		this.wrapper.innerHTML = `
			<div class="gantt-canvas ${
				this.rows.length ? "" : "empty"
			}" style="width: calc(var(--gantt-name-width) + ${this.width}px)">
				${this.header_html()}
				<div class="gantt-body" ${this.rows.length ? `role="list"` : ""}>
					<div class="gantt-grid" style="width: ${this.width}px"></div>
					${
						this.rows.length
							? `<div class="gantt-space" style="height: ${this.row_top(
									this.rows.length
							  )}px"></div>`
							: `<div class="gantt-empty"></div>`
					}
				</div>
			</div>`;
		if (!this.rows.length) {
			this.wrapper.querySelector(".gantt-empty").append(this.opts.get_empty?.() || "");
		}
		// one button for every draw, so a panel it opened stays with it
		if (this.opts.columns_button) {
			this.wrapper.querySelector(".gantt-name-head").prepend(this.opts.columns_button);
		}
		this.drawn_days = null;
		if (show) {
			this.scroll_to(show.date, show.where);
		} else if (keep_scroll && anchor) {
			const index = kept ? this.index_by_key.get(kept.key) : undefined;
			let to = index === undefined ? top : this.row_top(index) - kept.offset;
			const end = this.wrapper.scrollHeight - this.wrapper.clientHeight;
			// a short list can't keep the row in place: stop on a whole row, not part of one
			if (to > end) to = Math.floor(end / this.row_height) * this.row_height;
			this.wrapper.scrollTo({ left: this.x_of(anchor), top: to });
		} else if (!this.first_scroll_done) {
			this.first_scroll_done = true;
			this.scroll_to_today();
		}
		this.draw_rows();
		this.draw_scale();
		this.on_scroll();
		this.draw_arrows();
		this.restore_focus(focused);
	}

	render_late() {
		this.render({ keep_scroll: true });
		if (!this.render_waiting) this.opts.on_late_draw?.();
	}

	/** Every row has the same height, so a row's place is known also when it is not drawn. */
	setup_rows() {
		const style = getComputedStyle(this.wrapper);
		this.row_height = parseFloat(style.getPropertyValue("--gantt-row-height"));
		// the rows on the page, by their place in `rows`
		this.drawn = new Map();
		this.index_by_key = new Map();
		// the first one, when a row is in more than one group
		this.index_by_id = new Map();
		this.rows.forEach((row, index) => {
			this.index_by_key.set(this.row_key(row), index);
			const id = row.type === "task" ? String(row.task.id) : null;
			if (id !== null && !this.index_by_id.has(id)) this.index_by_id.set(id, index);
		});
	}

	row_key({ type, key, group, task }) {
		return JSON.stringify(type === "task" ? [type, group, String(task.id)] : [type, key]);
	}

	row_top(index) {
		return index * this.row_height;
	}

	/** The places of the rows on screen, `last` not included; with `whole`, not those cut off. */
	rows_on_screen(whole = false) {
		const header = this.wrapper.querySelector(".gantt-header")?.offsetHeight || 0;
		// until the page sets its height, the timeline is as tall as all its rows
		const height = Math.min(this.wrapper.clientHeight, window.innerHeight) - header;
		const first = this.wrapper.scrollTop / this.row_height;
		const last = (this.wrapper.scrollTop + height) / this.row_height;
		return whole
			? { first: Math.ceil(first), last: Math.floor(last) }
			: { first: Math.floor(first), last: Math.ceil(last) };
	}

	/** Whether all of a row is below the header and above the bottom. */
	is_row_on_screen(index) {
		const { first, last } = this.rows_on_screen(true);
		return index >= first && index < last;
	}

	/** Draws the rows near the screen, and those `also` asked for; the others are only space. */
	draw_rows(also = []) {
		if (!this.rows.length) {
			this.edges = [];
			return;
		}
		const { drawn } = this;
		const wanted = new Set(also);
		const { first, last } = this.rows_on_screen();
		for (let i = first - ROW_BUFFER; i < last + ROW_BUFFER; i++) wanted.add(i);
		for (const [index, { el }] of drawn) {
			if (this.drag && el.contains(this.drag.el)) wanted.add(index);
			// Tab goes to the rows next to it
			if (el.contains(document.activeElement)) {
				[index - 1, index, index + 1].forEach((i) => wanted.add(i));
			}
		}
		for (const [index, { el }] of drawn) {
			if (wanted.has(index)) continue;
			el.remove();
			drawn.delete(index);
		}
		const indexes = [...wanted]
			.filter((index) => index >= 0 && index < this.rows.length)
			.sort((a, b) => a - b);
		const added = indexes.filter((index) => !drawn.has(index));
		const template = document.createElement("template");
		template.innerHTML = added.map((index) => this.any_row_html(this.rows[index])).join("");
		const elements = [...template.content.children];
		added.forEach((index, i) => {
			const el = elements[i];
			el.setAttribute("role", "listitem");
			el.setAttribute("aria-setsize", this.rows.length);
			el.setAttribute("aria-posinset", index + 1);
			drawn.set(index, { el, edge: this.edge_of(el, this.rows[index]) });
		});
		let previous = this.wrapper.querySelector(".gantt-grid");
		let next = 0;
		for (const index of indexes) {
			const { el } = drawn.get(index);
			el.style.marginTop = this.row_top(index - next) + "px";
			// one that is in its place keeps its focus and its drag
			if (previous.nextElementSibling !== el) previous.after(el);
			previous = el;
			next = index + 1;
		}
		this.wrapper.querySelector(".gantt-space").style.height =
			this.row_top(this.rows.length - next) + "px";
		this.mark_labels_on_today(added.map((index) => drawn.get(index).el));
		this.edges = indexes.map((index) => drawn.get(index).edge).filter(Boolean);
	}

	edge_of(el, { type, task }) {
		if (type !== "task") return null;
		const label = el.querySelector(".gantt-label");
		return {
			el: el.querySelector(".gantt-edge"),
			label,
			task,
			bar: this.bar_of(this.shown(task)),
			label_x: parseFloat(label.style.left),
		};
	}

	/** The selected row when it is on screen, or else the first one that is, and how far down. */
	row_on_screen() {
		if (!this.rows) return null;
		const { first, last } = this.rows_on_screen(true);
		const rows = this.rows
			.slice(first, last)
			.map((row, i) => ({ row, index: first + i }))
			.filter(({ row }) => row.type !== "more");
		const found =
			rows.find(({ row }) => row.task && String(row.task.id) === this.selected_id) ||
			rows.find(({ row }) => row.task) ||
			rows[0];
		if (!found) return null;
		const offset = this.row_top(found.index) - this.wrapper.scrollTop;
		return { key: this.row_key(found.row), offset };
	}

	/** What has the focus, to find it again after it is drawn again. */
	focused_part() {
		const el = document.activeElement;
		const name =
			this.wrapper.contains(el) &&
			el !== this.wrapper &&
			FOCUSABLE.find((name) => el.classList.contains(name));
		if (!name) return null;
		const [index] = [...this.drawn].find(([, row]) => row.el.contains(el)) || [];
		const key = index === undefined ? null : this.row_key(this.rows[index]);
		return { name, key, id: el.dataset.id };
	}

	restore_focus(part) {
		if (!part) return;
		const { name, key, id } = part;
		if (!key) {
			this.wrapper.querySelector(`.${name}`)?.focus({ preventScroll: true });
			if (!this.wrapper.contains(document.activeElement)) this.focus_row(0);
			return;
		}
		// it can be in another group now
		const index = this.index_by_key.get(key) ?? this.index_by_id.get(id);
		this.focus_row(index, [name, "gantt-name"]);
	}

	/** Focuses the first of these parts that shows: a phone has no names. */
	focus_row(index, names = ["gantt-name", "gantt-bar", "gantt-point"]) {
		if (!this.rows[index]) return;
		this.draw_rows([index - 1, index, index + 1]);
		const { el } = this.drawn.get(index);
		for (const name of names) {
			el.querySelector(`.${name}`)?.focus({ preventScroll: true });
			if (el.contains(document.activeElement)) return;
		}
	}

	focus_task(id) {
		this.focus_row(this.index_by_id.get(String(id)));
	}

	focus_first() {
		if (this.rows.length) this.focus_row(0);
		else this.wrapper.querySelector(".es-button")?.focus({ preventScroll: true });
	}

	setup_scale() {
		this.day_width = ZOOMS[this.zoom].day_width;
		const range = this.opts.get_range?.() || { from: moment(), to: moment() };
		const screen_days = Math.ceil(
			(this.wrapper.clientWidth || window.innerWidth) / this.day_width
		);
		const today = wall_time(frappe.datetime.get_today());
		const most = this.max_days;
		this.origin = moment.max(
			wall_time(range.from).startOf("day").subtract(screen_days, "days"),
			today.clone().subtract(most, "days")
		);
		const last = moment.min(
			wall_time(range.to).startOf("day").add(screen_days, "days"),
			today.clone().add(most, "days")
		);
		this.days = last.diff(this.origin, "days") + 1;
		this.width = this.days * this.day_width;
	}

	/** How far from today the timeline can go. */
	get max_days() {
		return Math.floor(MAX_WIDTH / 2 / this.day_width);
	}

	can_reach(date) {
		const today = wall_time(frappe.datetime.get_today());
		return Math.abs(wall_time(date).diff(today, "days")) < this.max_days;
	}

	is_drawn(date) {
		const x = this.x_of(date);
		return x >= 0 && x <= this.width;
	}

	x_of(value) {
		return (wall_time(value).diff(this.origin, "minutes") / MINUTES_PER_DAY) * this.day_width;
	}

	/** A label today's line runs through gets a background, so the line stops at it. */
	mark_labels_on_today(rows) {
		const x = this.today_x();
		for (const row of rows) {
			for (const label of row.querySelectorAll(".gantt-label:not(.inside)")) {
				const left = Number.parseFloat(label.style.left);
				label.classList.toggle("on-today", left < x && left + label.offsetWidth > x);
			}
		}
	}

	/** Where today's line is: now, or the middle of today on a timeline of days. */
	today_x() {
		return this.opts.datetime
			? this.x_of(frappe.datetime.now_datetime())
			: this.x_of(frappe.datetime.get_today()) + this.day_width / 2;
	}

	date_at(x) {
		return this.origin.clone().add(Math.floor(x / this.day_width), "days");
	}

	bar_of(task) {
		const x = this.x_of(task.start);
		if (task.point) return { x: this.opts.datetime ? x : x + this.day_width / 2, width: 0 };
		const end = moment(task.end).isBefore(task.start) ? task.start : task.end;
		const right = this.opts.datetime ? this.x_of(end) : this.x_of(end) + this.day_width;
		return { x, width: Math.max(6, right - x) };
	}

	/** The part of a bar that is on the canvas; its width is 0 when none is. */
	clip({ x, width }) {
		const left = Math.max(0, x);
		return { x: left, width: Math.max(0, Math.min(this.width, x + width) - left) };
	}

	label_x(task, bar) {
		return task.point ? bar.x + 10 : bar.x + bar.width + 8;
	}

	/** The columns beside the name: { key, label, width, align, html(task) }. */
	set_columns() {
		this.columns = this.is_phone() ? [] : this.opts.get_columns?.() || [];
		const width = this.columns.reduce((sum, column) => sum + column.width, 0);
		this.wrapper.classList.toggle("has-columns", this.columns.length > 0);
		this.wrapper.style.setProperty("--gantt-columns-width", `${width}px`);
	}

	columns_head_html() {
		return this.columns
			.map(
				(column) =>
					`<span class="gantt-cell ellipsis ${column.align || ""}" style="width: ${
						column.width
					}px">${frappe.utils.escape_html(column.label)}</span>`
			)
			.join("");
	}

	cells_html(task) {
		if (!this.columns.length) return "";
		const cells = this.columns.map(
			(column) =>
				`<span class="gantt-cell ${column.align || ""}" style="width: ${column.width}px">${
					column.html(task) || `<span class="gantt-cell-empty">–</span>`
				}</span>`
		);
		return cells.join("") + `<span class="gantt-cell-end"></span>`;
	}

	header_html() {
		return `
			<div class="gantt-header">
				<div class="gantt-name-head">${this.toggle_all_html()}<span class="gantt-name-label ellipsis">${frappe.utils.escape_html(
			this.opts.column_label
		)}</span>${this.columns_head_html()}</div>
				<div class="gantt-scale" data-zoom="${this.zoom}" style="width: ${this.width}px"></div>
			</div>`;
	}

	/** Draws the header's dates and the shading: only what is on screen, and a screen each side. */
	draw_scale() {
		const left = Math.floor(this.wrapper.scrollLeft / this.day_width);
		const count = Math.ceil(this.view_width() / this.day_width);
		const right = Math.min(this.days, left + count);
		if (this.drawn_days && left >= this.drawn_days.first && right <= this.drawn_days.last) {
			return;
		}
		const { upper, lower } = ZOOMS[this.zoom];
		const begin = this.origin
			.clone()
			.add(left - count, "days")
			.startOf(upper)
			.startOf(lower === "week" ? "week" : "day");
		this.drawn_days = {
			first: Math.max(0, begin.diff(this.origin, "days")),
			last: Math.min(this.days, right + count),
		};
		const scale = this.wrapper.querySelector(".gantt-scale");
		scale.innerHTML = this.scale_html();
		this.wrapper.querySelector(".gantt-grid").innerHTML = this.grid_html();
		this.upper_labels = [...scale.querySelectorAll(".gantt-upper")];
	}

	scale_html() {
		const { upper, lower } = this.units();
		const today = frappe.datetime.get_today();
		const upper_html = upper
			.map(
				(unit) =>
					`<div class="gantt-upper" data-x="${unit.x}" data-width="${
						unit.width
					}" style="left: ${unit.x}px; max-width: ${unit.width}px">${
						unit.today ? __("{0} · Today", [unit.label]) : unit.label
					}</div>`
			)
			.join("");
		const lower_html = lower
			.map(
				(unit) =>
					`<div class="gantt-lower ${unit.muted ? "muted" : ""} ${
						unit.key === today && this.zoom === "Day" ? "today" : ""
					}" style="left: ${unit.x}px; width: ${unit.width}px"><span>${
						unit.label
					}</span></div>`
			)
			.join("");
		return upper_html + lower_html;
	}

	units() {
		const zoom = ZOOMS[this.zoom];
		const upper = [];
		const lower = [];
		const today = frappe.datetime.get_today();
		for (let i = this.drawn_days.first; i < this.drawn_days.last; i++) {
			const day = this.origin.clone().add(i, "days");
			const x = i * this.day_width;
			const weekend = this.is_off(day);
			const upper_key = this.unit_key(day, zoom.upper);
			if (upper.at(-1)?.key !== upper_key) {
				upper.push({
					key: upper_key,
					label: this.unit_label(day, zoom.upper, true),
					x,
					width: 0,
					today: zoom.upper === "day" && upper_key === today,
				});
			}
			upper.at(-1).width += this.day_width;
			if (zoom.lower === "hour") {
				for (let hour = 0; hour < 24; hour++) {
					lower.push({
						key: `${upper_key} ${hour}`,
						label: String(hour).padStart(2, "0") + ":00",
						x: x + hour * HOUR_WIDTH,
						width: HOUR_WIDTH,
						muted: weekend || this.is_night(hour),
					});
				}
				continue;
			}
			const lower_key = this.unit_key(day, zoom.lower);
			if (lower.at(-1)?.key !== lower_key) {
				lower.push({
					key: lower_key,
					label: this.unit_label(day, zoom.lower, false),
					x,
					width: 0,
					muted: zoom.lower === "day" && weekend,
				});
			}
			lower.at(-1).width += this.day_width;
		}
		return { upper, lower };
	}

	unit_key(day, unit) {
		if (unit === "day") return day.format("YYYY-MM-DD");
		if (unit === "week") return day.clone().startOf("week").format("YYYY-MM-DD");
		if (unit === "month") return day.format("YYYY-MM");
		return day.format("YYYY");
	}

	unit_label(day, unit, upper) {
		const label = (options, date = day) => formatter(options).format(date.toDate());
		if (unit === "day") return upper ? label({ weekday: "short", ...DAY }) : day.format("D");
		if (unit === "week") return label(DAY, day.clone().startOf("week"));
		if (unit === "month")
			return upper ? label({ month: "long", year: "numeric" }) : label({ month: "short" });
		return day.format("YYYY");
	}

	is_night(hour) {
		return hour < 9 || hour >= 18;
	}

	grid_html() {
		const shades = [];
		if (this.zoom === "Day" || this.zoom === "Hour") {
			for (let i = this.drawn_days.first; i < this.drawn_days.last; i++) {
				const day = this.origin.clone().add(i, "days");
				const x = i * this.day_width;
				if (this.is_off(day)) {
					const holiday = this.opts.get_calendar()?.holidays[day.format("YYYY-MM-DD")];
					const label =
						this.zoom === "Day" && !holiday?.weekly_off ? holiday?.label : "";
					shades.push([x, this.day_width, label]);
				} else if (this.zoom === "Hour") {
					shades.push([x, 9 * HOUR_WIDTH], [x + 18 * HOUR_WIDTH, 6 * HOUR_WIDTH]);
				}
			}
		}
		return `
			${shades
				.map(
					([x, w, label]) =>
						`<div class="gantt-off" style="left: ${x}px; width: ${w}px">${
							label
								? `<span class="gantt-holiday">${frappe.utils.escape_html(
										label
								  )}</span>`
								: ""
						}</div>`
				)
				.join("")}
			<div class="gantt-today" style="left: ${this.today_x()}px"></div>`;
	}

	/** A holiday, or a weekend when no calendar covers the day. */
	is_off(day) {
		const date = day.format("YYYY-MM-DD");
		const { holidays, covered } = this.opts.get_calendar() || {};
		if (holidays?.[date]) return true;
		if (covered?.some((range) => range.from <= date && date <= range.to)) return false;
		return [0, 6].includes(day.day());
	}

	/** Null for a range too long to count. */
	working_days(start, end) {
		let count = 0;
		const last = wall_time(end);
		if (last.diff(wall_time(start), "days") > MAX_COUNTED_DAYS) return null;
		for (let day = wall_time(start); !day.isAfter(last, "day"); day.add(1, "day")) {
			if (!this.is_off(day)) count++;
		}
		return count;
	}

	/** The day itself, or the next working one, going back when `step` is -1. */
	working_day(day, step = 1) {
		const working = moment(day);
		while (this.is_off(working)) working.add(step, "day");
		return working;
	}

	/** The day `count` working days on from `start`, which is one. */
	add_working_days(start, count) {
		const day = moment(start);
		for (let left = count - 1; left > 0; ) {
			day.add(1, "day");
			if (!this.is_off(day)) left--;
		}
		return day;
	}

	/** Where whole days are, as leave is. */
	days_style({ from, to }, offset = 0) {
		const days = wall_time(to).diff(wall_time(from), "days") + 1;
		return `left: ${this.x_of(from) - offset}px; width: ${days * this.day_width}px`;
	}

	busy_bands(ranges, offset = 0) {
		return ranges
			.map(
				(range) =>
					`<div class="gantt-busy" style="${this.days_style(range, offset)}"></div>`
			)
			.join("");
	}

	any_row_html(row) {
		if (row.type === "group") return this.group_row_html(row);
		if (row.type === "more") return this.more_row_html(row);
		return this.row_html(row.task, row.group);
	}

	toggle_all_html() {
		if (!this.grouped) return "";
		const all_open = this.rows.every((row) => row.type !== "group" || row.open);
		const label = all_open ? __("Close all groups") : __("Open all groups");
		return frappe.ui.button.html({
			icon: all_open ? "chevrons-down" : "chevrons-right",
			variant: "ghost",
			size: "xs",
			attrs: { "aria-label": label, "data-tooltip": label },
			css_class: "gantt-toggle-all",
		});
	}

	group_row_html(row) {
		return `
			<div class="gantt-row gantt-group-row" data-row-group="${frappe.utils.escape_html(row.key)}">
				<button type="button" class="gantt-name gantt-group" data-group="${frappe.utils.escape_html(
					row.key
				)}" aria-expanded="${row.open}">
					${frappe.utils.icon(row.open ? "chevron-down" : "chevron-right", "sm")}
					<span class="gantt-group-label">${row.label_html}</span>
					<span class="gantt-group-count">${this.group_count(row)}</span>
				</button>
				<div class="gantt-lane" style="width: ${this.width}px">${this.rollup_html(row)}${
			row.user ? this.user_busy_html(row.user) : ""
		}</div>
			</div>`;
	}

	/** One thin bar for the loaded rows of a group, with their dates. */
	rollup_html({ span }) {
		if (!span) return "";
		const bar = this.bar_of({ ...span, point: false });
		const shown = this.clip(bar);
		if (!shown.width) return "";
		const dates = frappe.utils.escape_html(this.format_range(span.start, span.end, false));
		return `<div class="gantt-rollup state-${span.state}" style="left: ${shown.x}px; width: ${
			shown.width
		}px"></div><span class="gantt-rollup-dates" style="left: ${
			bar.x + bar.width + 8
		}px">${dates}</span>`;
	}

	/** With rows in other dates, also how many there are in all. */
	group_count({ count, total }) {
		const [shown, all] = [count, total].map((number) => format_number(number, null, 0));
		return count === total ? shown : __("{0} of {1}", [shown, all]);
	}

	user_busy_html(user) {
		const ranges = this.opts.get_calendar?.()?.busy?.[user] || [];
		return ranges
			.map((range) => {
				const label = __("On leave · {0}", [range.label || ""]);
				return `<div class="gantt-busy-band" style="${this.days_style(
					range
				)}" data-tooltip="${frappe.utils.escape_html(
					label
				)}"><span class="ellipsis">${frappe.utils.escape_html(label)}</span></div>`;
			})
			.join("");
	}

	more_row_html({ text }) {
		return `
			<div class="gantt-row gantt-more-row">
				<div class="gantt-name">
					<span class="gantt-more-left ellipsis">${text}</span>
					${frappe.ui.button.html({
						label: __("Filter"),
						size: "xs",
						variant: "outline",
						css_class: "gantt-filter",
					})}
				</div>
				<div class="gantt-lane" style="width: ${this.width}px"></div>
			</div>`;
	}

	/** `group` is the key of the group the row is in; "" for the group of no value. */
	row_html(task, group = null) {
		const preview = this.preview?.get(String(task.id));
		const bar = this.bar_of(preview && !preview.pushed ? { ...task, ...preview } : task);
		const shown = this.clip(bar);
		const id = frappe.utils.escape_html(String(task.id));
		const title = frappe.utils.escape_html(task.name);
		const spoken = [
			task.name,
			this.format_range(task.start, task.end, task.point),
			task.status,
			task.progress ? `${Math.round(task.progress)}%` : "",
			...this.notes_of(task).map(([, text]) => text),
		];
		const aria_label = frappe.utils.escape_html(spoken.filter(Boolean).join(", "));
		const { done } = task;
		const muted = done || task.stopped ? "muted" : "";
		const name = `
			<button type="button" class="gantt-name ${muted}" data-id="${id}">
				<span class="ellipsis">${title}</span>${this.cells_html(task)}
			</button>`;
		const custom_class = frappe.utils.escape_html(
			[task.custom_class, `tone-${task.tone}`, `state-${task.state}`].join(" ")
		);
		const editable = task.editable && this.opts.on_change ? "editable" : "";
		const can_resize = editable && task.resizable && shown.width >= 30;
		const handle = (mode) => `<span class="gantt-handle" data-mode="${mode}"></span>`;
		const progress_end = bar.x + (bar.width * Math.min(100, task.progress)) / 100;
		const progress = ((progress_end - shown.x) / shown.width) * 100;
		const marker = task.point
			? `<div class="gantt-point ${custom_class} ${editable}" role="button" tabindex="0" data-id="${id}" aria-label="${aria_label}" style="left: ${bar.x}px"></div>`
			: `<div class="gantt-bar ${custom_class} ${editable}" role="button" tabindex="0" data-id="${id}" aria-label="${aria_label}" style="left: ${
					shown.x
			  }px; width: ${shown.width}px" ${shown.width ? "" : "hidden"}>
					${can_resize && !task.no_end && !task.bad_dates && bar.x >= 0 ? handle("start") : ""}
					${can_resize && bar.x + bar.width <= this.width ? handle("end") : ""}
					${this.busy_bands([...(task.busy || []), ...(task.off || [])], shown.x)}
					${
						done && shown.width >= 24
							? `<span class="gantt-bar-check">${frappe.utils.icon(
									"check",
									"xs"
							  )}</span>`
							: ""
					}
					${
						progress > 0
							? `<div class="gantt-bar-progress" style="width: ${Math.min(
									100,
									progress
							  )}%"></div>`
							: ""
					}
				</div>`;
		const label_x = this.label_x(task, bar);
		return `
			<div class="gantt-row ${group === null ? "" : "in-group"} ${
			String(task.id) === this.selected_id ? "selected" : ""
		}" data-id="${id}" data-row-group="${frappe.utils.escape_html(group ?? "")}">
				${name}
				<div class="gantt-lane" style="width: ${this.width}px">
					${this.ghost_html(task)}
					${this.preview_html(task, preview)}
					${marker}
					<span class="gantt-label ${muted}" style="left: ${label_x}px">${
			task.state === "stopped" ? `<s>${title}</s>` : title
		}${this.notes_html(task)}</span>
					<button type="button" class="gantt-edge" data-id="${id}" hidden></button>
				</div>
			</div>`;
	}

	/** Where the bar was at the compared date, as a dashed box. */
	ghost_html(task) {
		const was = task.change?.was;
		if (!was?.start || task.point) return "";
		const bar = this.clip(
			this.bar_of({ ...task, start: was.start, end: was.end || was.start })
		);
		if (!bar.width) return "";
		return `<div class="gantt-ghost" style="left: ${bar.x}px; width: ${bar.width}px"></div>`;
	}

	/** A dashed box where a pushed row would go, or where an edited row was. */
	preview_html(task, preview) {
		if (!preview || task.point) return "";
		const dates = preview.pushed ? preview : task;
		const bar = this.clip(this.bar_of({ ...task, start: dates.start, end: dates.end }));
		if (!bar.width) return "";
		const kind = preview.pushed ? "pushed" : "";
		return `<div class="gantt-ghost ${kind}" style="left: ${bar.x}px; width: ${bar.width}px"></div>`;
	}

	note_html(kind, text) {
		return `<span class="gantt-note ${kind}"> · ${frappe.utils.escape_html(text)}</span>`;
	}

	late_of({ late_days, overdue, waits_for_late }) {
		if (late_days > 0) return [["late", __("{0}d late", [late_days])]];
		if (overdue) return [["late", __("late")]];
		if (waits_for_late) {
			return [
				[
					"warning",
					__("waits for {0}", [waits_for_late.full_name || waits_for_late.name]),
				],
			];
		}
		return [];
	}

	late_html(task) {
		return this.late_of(task)
			.map((note) => this.note_html(...note))
			.join("");
	}

	notes_html(task) {
		const notes = this.notes_of(task);
		if (task.stopped) notes.unshift(["", task.stopped]);
		return notes.map((note) => this.note_html(...note)).join("");
	}

	/** What to know about a row besides its status, as [kind, text]. */
	notes_of(task) {
		const notes = this.late_of(task);
		if (task.bad_dates) notes.push(["warning", __("end is before start")]);
		else if (task.no_end) notes.push(["warning", __("no end date")]);
		const change = task.change;
		if (change?.added) notes.push(["added", __("new")]);
		else if (change) {
			notes.push([change.shift > 0 ? "warning" : "moved", this.change_text(change)]);
		}
		const leave = task.busy?.[0];
		if (leave) {
			const who = frappe.user_info(leave.user).fullname.split(" ")[0];
			const days = this.format_days(leave.from, leave.to);
			const more = task.busy.length - 1;
			notes.push([
				"warning",
				more
					? __("{0} on leave {1}, and {2} more", [who, days, more])
					: __("{0} on leave {1}", [who, days]),
			]);
		}
		return notes;
	}

	/** Without `by`, it is the user's own last move. */
	change_text({ shift, by }) {
		if (!by) {
			if (!shift) return __("moved");
			return shift > 0 ? __("{0}d later", [shift]) : __("{0}d earlier", [-shift]);
		}
		const who = frappe.user_info(by).fullname.split(" ")[0];
		if (!shift) return __("moved by {0}", [who]);
		return shift > 0
			? __("{0}d later by {1}", [shift, who])
			: __("{0}d earlier by {1}", [-shift, who]);
	}

	/** The dates that show: without the names, and without a side panel that floats over them. */
	view_width() {
		const name_width = this.wrapper.querySelector(".gantt-name-head")?.offsetWidth || 0;
		return this.wrapper.clientWidth - name_width - (this.opts.get_covered_width?.() || 0);
	}

	on_scroll() {
		if (this.scroll_frame) return;
		this.scroll_frame = requestAnimationFrame(() => {
			this.scroll_frame = null;
			if (this.is_hidden || !this.origin) return;
			this.draw_rows();
			this.draw_scale();
			const left = this.wrapper.scrollLeft;
			for (const el of this.upper_labels) {
				const x = Number(el.dataset.x);
				const width = Number(el.dataset.width);
				el.style.left = Math.max(x, Math.min(left, x + width - UPPER_LABEL_ROOM)) + "px";
			}
			this.update_edges();
			const { last } = this.rows_on_screen();
			if (last + ROW_BUFFER >= this.rows.length) this.opts.on_end?.();
		});
		clearTimeout(this.visible_timer);
		this.visible_timer = setTimeout(() => {
			this.report_visible();
			this.update_rows_hint();
		}, 150);
	}

	/** When no row on screen has a bar in the dates on screen: a button to the rows that do. */
	update_rows_hint() {
		const has_bar = this.bar_in_view();
		const { first, last } = this.rows_on_screen(true);
		const above = [];
		const below = [];
		if (this.origin && !this.rows.slice(first, last).some(has_bar)) {
			this.rows.forEach((row, index) => {
				if (has_bar(row)) (index < first ? above : below).push(index);
			});
		}
		const indexes = below.length ? below : above;
		this.rows_hint.hidden = !indexes.length;
		if (!indexes.length) return;
		this.rows_hint_index = indexes[0];
		const label =
			indexes.length === 1
				? __("1 row in these dates")
				: __("{0} rows in these dates", [indexes.length]);
		frappe.ui.button.dress(this.rows_hint, {
			label,
			icon: below.length ? "arrow-down" : "arrow-up",
		});
	}

	update_edges() {
		const left = this.wrapper.scrollLeft;
		const right = left + this.view_width();
		for (const edge of this.edges) {
			const { el, label, task, bar } = edge;
			if (this.drag?.task === task) continue;
			const side =
				bar.x + bar.width < left + 4
					? "left"
					: bar.x > right - (this.is_phone() ? 60 : 4)
					? "right"
					: null;
			el.hidden = !side;
			label.hidden = !!side;
			if (!side) {
				this.place_label(edge, left, right);
				continue;
			}
			if (edge.side !== side) {
				edge.side = side;
				el.dataset.side = side;
				const at_end = side === "left" && !task.point && !task.bad_dates;
				const shown = this.shown(task);
				const date = at_end ? shown.end : shown.start;
				const when =
					this.zoom === "Hour" ? this.format(date) : this.format_days(date, date);
				// a phone has no name column: the chip is the row's only name
				const name = this.is_phone()
					? `<span class="ellipsis">${frappe.utils.escape_html(task.name)}</span> · `
					: "";
				const text = name + frappe.utils.escape_html(when) + this.late_html(task);
				el.innerHTML = side === "left" ? `‹ ${text}` : `${text} ›`;
			}
			el.style.left = (side === "left" ? left + 6 : right - 6) + "px";
		}
	}

	/** A long bar whose end is off screen, or any long bar on a phone, shows its name inside. */
	place_label(edge, left, right) {
		const { label, task, bar } = edge;
		if (task.point) return;
		const from = Math.max(bar.x, left);
		const room = Math.min(bar.x + bar.width, right) - from;
		// a phone has no name column, so even a short visible part carries the name
		const fits = room >= (this.is_phone() ? 60 : 140);
		const inside = fits && bar.x + bar.width > right - 160;
		label.classList.toggle("inside", inside);
		label.style.left = (inside ? from + 8 : edge.label_x) + "px";
		if (inside) label.style.maxWidth = room - 16 + "px";
		else label.style.removeProperty("max-width");
	}

	is_phone() {
		return window.matchMedia("(max-width: 767.98px)").matches;
	}

	format(value) {
		const date = wall_time(value);
		if (!date.isValid()) return "";
		const options = this.opts.datetime ? { ...DAY, ...TIME } : DAY;
		return formatter(with_year(options, date)).format(date.toDate());
	}

	/** Whole days, as leave and holidays are: no times even on a timeline of times. */
	format_days(from, to) {
		return this.format_between(from, to, DAY);
	}

	format_range(start, end, point) {
		if (point) return this.format(start);
		return this.format_between(start, end, this.opts.datetime ? { ...DAY, ...TIME } : DAY);
	}

	format_between(start, end, options) {
		const [from, to] = [wall_time(start), wall_time(end)];
		if (!from.isValid() || !to.isValid()) return this.format(from.isValid() ? start : end);
		const format = formatter(with_year(options, from, to));
		if (from.isSame(to)) return format.format(from.toDate());
		// not for a browser to put in order
		if (to.isBefore(from)) {
			return __("{0} to {1}", [format.format(from.toDate()), format.format(to.toDate())]);
		}
		return format.formatRange(from.toDate(), to.toDate());
	}

	/** Whether something that ends then is still going on at a start. */
	overlaps(end, start) {
		return this.opts.datetime
			? wall_time(end).isAfter(wall_time(start))
			: !wall_time(end).isBefore(wall_time(start), "day");
	}

	get step_minutes() {
		return this.opts.datetime && this.zoom === "Hour" ? 30 : MINUTES_PER_DAY;
	}

	on_pointerdown(e) {
		this.suppress_click = false;
		this.closed_add_menu = this.add_menu_closing;
		// a finger always moves a little, and one that scrolls doesn't click
		this.pressed_at = e.pointerType === "touch" ? null : [e.clientX, e.clientY];
		// a finger on a bar scrolls the timeline; dates change in the side panel
		if (e.button !== 0 || e.pointerType === "touch") return;
		if (this.drag) return this.cancel_drag();
		const el = e.target.closest(".gantt-bar.editable, .gantt-point.editable");
		const locked = !el && e.target.closest(".gantt-bar, .gantt-point");
		if (locked) this.watch_locked_drag(e, this.task_of(locked));
		if (!el) return;
		const task = this.task_of(el);
		this.drag = {
			el,
			task,
			pointer_id: e.pointerId,
			mode: e.target.closest(".gantt-handle")?.dataset.mode || "move",
			x0: e.clientX,
			x: e.clientX,
			scroll0: this.wrapper.scrollLeft,
			delta: 0,
			moved: false,
			label: el.parentElement.querySelector(".gantt-label"),
		};
		el.setPointerCapture(e.pointerId);
		el.addEventListener("pointermove", this.on_pointermove);
		el.addEventListener("pointerup", this.on_pointerup);
		el.addEventListener("pointercancel", this.cancel_drag);
		document.addEventListener("keydown", this.on_drag_key, true);
		// it reaches the document also when the bar is gone
		document.addEventListener("lostpointercapture", this.on_capture_lost);
	}

	on_pointermove = (e) => {
		const drag = this.drag;
		if (!drag || (!drag.moved && Math.abs(e.clientX - drag.x0) < 4)) return;
		drag.x = e.clientX;
		if (!drag.moved) this.load_dragged_calendar(drag);
		drag.moved = true;
		this.wrapper.classList.add("dragging");
		this.move_drag();
	};

	/** Draws the bar where the pointer is: the pointer or the timeline under it moved. */
	move_drag() {
		const drag = this.drag;
		const moved = drag.x - drag.x0 + this.wrapper.scrollLeft - drag.scroll0;
		const step_width = (this.day_width * this.step_minutes) / MINUTES_PER_DAY;
		drag.delta = Math.round(moved / step_width) * this.step_minutes;
		const { start, end } = this.dragged_dates(drag);
		const bar = this.bar_of({ ...drag.task, start, end });
		const shown = drag.task.point ? bar : this.clip(bar);
		drag.el.style.left = shown.x + "px";
		if (!drag.task.point) drag.el.style.width = shown.width + "px";
		drag.label.hidden = false;
		drag.label.classList.add("dragged");
		drag.label.style.left = this.label_x(drag.task, bar) + "px";
		const dates = this.format_range(start, end, drag.task.point);
		drag.notes = this.check_move(drag.task, start, end);
		drag.label.innerHTML =
			frappe.utils.escape_html(`${drag.task.name} · ${dates}`) +
			drag.notes
				.map(([kind, text]) => this.note_html(kind === "moved" ? "warning" : kind, text))
				.join("");
		this.set_preview(drag.task, start, end);
		this.keep_label_on_screen(drag.label, bar);
	}

	/** Puts a label that would run past the right edge before its bar, and inside the view. */
	keep_label_on_screen(label, bar) {
		const left = this.wrapper.scrollLeft + 8;
		const right = this.wrapper.scrollLeft + this.view_width() - 8;
		label.style.maxWidth = right - left + "px";
		const x = Number.parseFloat(label.style.left);
		const width = label.offsetWidth;
		if (x + width <= right) return;
		const before = bar.x - 8 - left;
		if (before >= width) return (label.style.left = bar.x - width - 8 + "px");
		// over its own bar it hides where the bar is: cut short on the side with more room
		if (before > right - x) {
			label.style.left = left + "px";
			label.style.maxWidth = before + "px";
		} else {
			label.style.maxWidth = right - x + "px";
		}
	}

	/**
	 * What a move to these dates does, as [kind, text]: it starts before one it waits for ends,
	 * it takes the same `resource` as another row at the same time, or it moves rows that wait
	 * for it. A warning only: the move still saves.
	 */
	check_move(task, start, end) {
		const day = (value) =>
			this.opts.datetime ? String(value).slice(0, 16) : String(value).slice(0, 10);
		const [from, to] = [day(start), day(end)];
		const notes = [];
		const blocker = (task.depends_on || [])
			.map(
				(id) =>
					this.tasks.find((other) => String(other.id) === id) ||
					this.opts.find_task?.(id)
			)
			.find(
				(other) =>
					other?.end &&
					(this.opts.datetime ? from < day(other.end) : from <= day(other.end))
			);
		if (blocker)
			notes.push([
				"late",
				__("starts before {0} ends", [blocker.full_name || blocker.name]),
			]);
		const resource = this.opts.resource;
		const value = resource && task.values?.[resource];
		const overlaps = (other) =>
			this.opts.datetime
				? day(other.start) < to && day(other.end) > from
				: day(other.start) <= to && day(other.end) >= from;
		const clash =
			value &&
			this.tasks.find(
				(other) =>
					other !== task &&
					other.start &&
					other.values?.[resource] === value &&
					!["done", "stopped"].includes(other.state) &&
					overlaps(other)
			);
		if (clash)
			notes.push(["warning", __("clashes with {0}", [clash.full_name || clash.name])]);
		const pushed = [...this.preview_of(task, start, end)].slice(1);
		if (pushed.length === 1) {
			const [[id, dates]] = pushed;
			const other = this.opts.find_task(id);
			notes.push([
				"moved",
				__("moves {0} to {1}", [other.full_name || other.name, this.format(dates.start)]),
			]);
		} else if (pushed.length) notes.push(["moved", __("moves {0} rows", [pushed.length])]);
		return notes;
	}

	/** The rows a save moves after this end, as the app's `gantt_moves_waiting` rule says. */
	pushed_by(task, end) {
		const moves = this.opts.moves_waiting;
		if (!moves) return [];
		return this.tasks.filter(
			(other) =>
				other.depends_on?.includes(String(task.id)) &&
				other.start &&
				other.end &&
				moment(other.start).isBefore(moment(end)) &&
				moves(other.values)
		);
	}

	/**
	 * Shows a row at dates not saved yet: its bar there, and a dashed box where each row it
	 * pushes would go, as the server moves them a day after its end. Without a task, clears it.
	 */
	set_preview(task, start, end) {
		if (!this.drag) this.held_preview = task ? [task, start, end] : null;
		const preview = task ? this.preview_of(task, start, end) : null;
		const key = preview && JSON.stringify([...preview]);
		if (key === this.preview_key) return;
		const ids = new Set([...(this.preview?.keys() || []), ...(preview?.keys() || [])]);
		this.preview = preview;
		this.preview_key = key;
		if (!this.rows?.length) return;
		for (const [index, { el }] of this.drawn) {
			const id = this.rows[index].task && String(this.rows[index].task.id);
			if (!ids.has(id) || (this.drag && el.contains(this.drag.el))) continue;
			el.remove();
			this.drawn.delete(index);
		}
		this.draw_rows();
		this.draw_arrows();
		this.update_edges();
	}

	/** Each row a save moves goes to a day after the end of the one it waits for, and so on down. */
	preview_of(task, start, end) {
		const dates = new Map([[String(task.id), { start, end }]]);
		const queue = [[task, end]];
		while (queue.length) {
			const [from, from_end] = queue.shift();
			for (const other of this.pushed_by(from, from_end)) {
				if (dates.has(String(other.id))) continue;
				const format =
					String(other.start).length > 10 ? "YYYY-MM-DD HH:mm:ss" : "YYYY-MM-DD";
				const days = moment(other.end.slice(0, 10)).diff(
					moment(other.start.slice(0, 10)),
					"days"
				);
				const new_start = moment(from_end).add(1, "day");
				const new_end = new_start.clone().add(days, "days");
				dates.set(String(other.id), {
					start: new_start.format(format),
					end: new_end.format(format),
					pushed: true,
				});
				queue.push([other, new_end.format(format)]);
			}
		}
		return dates;
	}

	/** A row at the dates the preview gives it. */
	shown(task) {
		const dates = this.preview?.get(String(task.id));
		return dates ? { ...task, start: dates.start, end: dates.end } : task;
	}

	/**
	 * How many working days a moved bar keeps: weekends and holidays don't count. 0 when it moves
	 * by plain days: a time, a point, dates to fix, only days off, or a very long bar.
	 */
	kept_working_days({ task, mode, delta }) {
		if (!delta || mode !== "move" || task.point || this.opts.datetime) return 0;
		if (task.bad_dates) return 0;
		return this.working_days(task.start, task.end) || 0;
	}

	/** The holidays a moved bar passes decide its dates. Returns a promise while they load. */
	load_dragged_calendar(drag) {
		if (drag.mode !== "move" || drag.task.point || this.opts.datetime) return null;
		const { start, end } = this.dragged_dates(drag);
		const dates = [start, end, drag.task.start, drag.task.end].sort();
		return this.opts.load_calendar?.(dates[0], dates[3]);
	}

	dragged_dates(drag) {
		const { task, mode, delta } = drag;
		const format = this.opts.datetime ? "YYYY-MM-DD HH:mm:ss" : "YYYY-MM-DD";
		let start = wall_time(task.start);
		// a bar that ends before it starts is drawn at its start
		let end = wall_time(task.bad_dates && mode !== "move" ? task.start : task.end);
		const working = this.kept_working_days(drag);
		if (working) {
			start = this.working_day(start.add(delta, "minutes"), Math.sign(delta));
			end = this.add_working_days(start, working);
			return { start: start.format(format), end: end.format(format) };
		}
		if (mode !== "end") start.add(delta, "minutes");
		if (mode !== "start") end.add(delta, "minutes");
		const shortest = this.opts.datetime ? 30 : 0;
		if (mode !== "move" && end.diff(start, "minutes") < shortest) {
			if (mode === "start") start = end.clone().subtract(shortest, "minutes");
			else end = start.clone().add(shortest, "minutes");
		}
		return { start: start.format(format), end: end.format(format) };
	}

	/** The dates a drag changes: a missing end stays missing unless the end itself is dragged. */
	changed_dates(drag) {
		const { task, mode } = drag;
		const dates = this.dragged_dates(drag);
		const differs = (a, b) => !wall_time(a).isSame(wall_time(b));
		const changed = {};
		if (mode !== "end" && differs(dates.start, task.start)) changed.start = dates.start;
		const moves_end = mode === "end" || (mode === "move" && !task.no_end);
		if (moves_end && (task.no_end || differs(dates.end, task.end))) changed.end = dates.end;
		return changed;
	}

	end_drag() {
		const drag = this.drag;
		this.drag = null;
		this.preview = this.preview_key = null;
		if (this.held_preview) this.set_preview(...this.held_preview);
		drag.el.removeEventListener("pointermove", this.on_pointermove);
		drag.el.removeEventListener("pointerup", this.on_pointerup);
		drag.el.removeEventListener("pointercancel", this.cancel_drag);
		document.removeEventListener("keydown", this.on_drag_key, true);
		document.removeEventListener("lostpointercapture", this.on_capture_lost);
		this.wrapper.classList.remove("dragging");
		drag.label?.classList.remove("dragged");
		// after the click that ends this press, which needs the same bar
		if (this.render_waiting) {
			setTimeout(() => this.render_waiting && this.render_late());
		}
		return drag;
	}

	on_pointerup = () => {
		const drag = this.end_drag();
		if (!drag.moved) return;
		this.suppress_click = true;
		if (!drag.delta) return this.render_late();
		this.drop(drag);
	};

	drop(drag) {
		const loading = this.load_dragged_calendar(drag);
		if (loading) return loading.then(() => this.drop(drag));
		const dates = this.changed_dates(drag);
		if (!dates.start && !dates.end) return this.render_late();
		const { start, end } = this.dragged_dates(drag);
		const warning = this.check_move(drag.task, start, end)
			.filter(([kind]) => kind !== "moved")
			.map(([, text]) => text)
			.join(", ");
		this.opts.on_change(drag.task, dates, warning);
	}

	on_capture_lost = (e) => {
		if (e.pointerId === this.drag?.pointer_id) this.cancel_drag();
	};

	cancel_drag = () => {
		if (!this.drag) return;
		const drag = this.end_drag();
		if (drag.moved) {
			this.suppress_click = true;
			this.render_late();
		}
	};

	on_drag_key = (e) => {
		if (e.key !== "Escape") return;
		e.stopPropagation();
		this.cancel_drag();
	};

	report_visible() {
		if (!this.opts.on_visible || !this.origin || this.is_hidden) return;
		const left = this.wrapper.scrollLeft;
		const at = (x) => this.time_at(x).format("YYYY-MM-DD");
		this.opts.on_visible({ from: at(left), to: at(left + this.view_width()) });
	}

	show_loading(side) {
		if (!this.loading_el) return;
		this.loading_el.hidden = !side;
		if (!side) return;
		this.loading_el.dataset.side = side;
		this.loading_el.textContent =
			side === "earlier" ? __("Loading earlier dates…") : __("Loading later dates…");
	}

	/** With `rows`, also scrolls down to the bars there: in one scroll, as a second stops the first. */
	scroll_to(date, where = "start", behavior = "auto", { rows = false } = {}) {
		const view = this.view_width();
		const x = this.x_of(date);
		const left = Math.max(0, where === "center" ? x - view / 2 : x - view * 0.3);
		const index = rows ? this.bars_index(date) : undefined;
		if (index === undefined) return this.wrapper.scrollTo({ left, behavior });
		this.wrapper.scrollTo({ left, top: this.row_top(index), behavior });
		this.draw_rows();
	}

	/**
	 * The date that `scroll_to` takes to show a picked day near the left edge, from the start
	 * of the working day by the hour.
	 */
	edge_date(date) {
		const view = this.view_width();
		const start = wall_time(date).add(this.zoom === "Hour" ? 7 : 0, "hours");
		const minutes = ((view * 0.3 - view * 0.03) / this.day_width) * MINUTES_PER_DAY;
		return start.add(Math.round(minutes), "minutes").format("YYYY-MM-DD HH:mm:ss");
	}

	/** The dates on screen after `scroll_to(date)`. */
	dates_at(date) {
		const view = this.view_width();
		const left = Math.max(0, this.x_of(date) - view * 0.3);
		const at = (x) => this.time_at(x).format("YYYY-MM-DD");
		return { from: at(left), to: at(left + view) };
	}

	/** Scrolls to a date; one further away than the canvas has its dates loaded first. */
	show_date(date) {
		if (this.is_drawn(date)) return this.scroll_to(date, "start", "smooth");
		const days = Math.ceil(this.view_width() / this.day_width);
		this.opts.on_visible?.({
			from: wall_time(date).format("YYYY-MM-DD"),
			to: wall_time(date).add(days, "days").format("YYYY-MM-DD"),
		});
		this.render({ keep_scroll: true });
		this.scroll_to(date);
	}

	/** Scrolls to a date the way the view's Go to does, which also loads dates out of range. */
	go_to(date, task = null) {
		if (this.opts.go_to) this.opts.go_to(date, task);
		else this.show_date(date);
	}

	scroll_to_today() {
		this.scroll_to(frappe.datetime.now_datetime(), "start", "auto");
	}

	task_of(el) {
		const id = el?.closest("[data-id]")?.dataset.id;
		return id == null ? null : this.tasks.find((task) => String(task.id) === id);
	}

	on_click(e) {
		const suppress = this.suppress_click;
		this.suppress_click = false;
		// a key press after a drag that took the click's bar away is no click to drop
		if (suppress && e.detail) return;
		const group = e.target.closest(".gantt-group");
		if (group) return this.opts.on_toggle_group?.(group.dataset.group);
		if (e.target.closest(".gantt-filter")) return this.opts.on_filter?.();
		if (e.target.closest(".gantt-toggle-all")) return this.opts.on_toggle_all?.();
		if (e.target.closest(".gantt-more-row, .gantt-group-row")) return;
		const edge = e.target.closest(".gantt-edge");
		if (edge) {
			const task = this.task_of(edge);
			return this.go_to(task.start, task);
		}
		const marker = e.target.closest(".gantt-bar, .gantt-point, .gantt-label");
		if (marker) return this.opts.on_select?.(this.task_of(marker));
		const name = e.target.closest(".gantt-name");
		if (name) {
			const task = this.task_of(name);
			// Enter and Space click a button with no click count; not after Keep editing
			return this.opts.on_select?.(task, {
				keyboard: !e.detail,
				on_show: () => requestAnimationFrame(() => this.reveal(task)),
			});
		}
		const lane = e.target.closest(".gantt-lane");
		if (lane && this.opts.on_add && !this.closed_add_menu && !this.was_dragged(e)) {
			this.show_add_menu(e);
		}
	}

	on_pointerover(e) {
		const el = e.target.closest(TOOLTIP_PARTS);
		if (el && el === this.tooltip_el && el.contains(e.relatedTarget)) return;
		// a scroll by Tab can move something else under the pointer
		if (!el && this.tooltip_el?.matches(":focus-visible")) return;
		this.hide_tooltip();
		if (!el || this.drag || e.pointerType === "touch") return;
		this.set_tooltip(el);
		this.place_tooltip(e.clientX);
		this.tooltip.onenter();
	}

	on_focusin(e) {
		const el = e.target.closest(TOOLTIP_PARTS);
		if (!el?.matches(":focus-visible")) return;
		this.hide_tooltip();
		this.set_tooltip(el);
		// after the scroll that brings it on screen, which hides the tooltip
		requestAnimationFrame(() => {
			if (this.tooltip_el !== el) return;
			const { left, right } = el.getBoundingClientRect();
			const end = this.wrapper.getBoundingClientRect().right;
			const start = el.closest(".gantt-lane") ? end - this.view_width() : left;
			this.place_tooltip((Math.max(left, start) + Math.min(right, end)) / 2);
			this.tooltip.schedule(0);
		});
	}

	set_tooltip(el) {
		this.tooltip_el = el;
		this.tooltip.set_text(el.dataset.tooltip || this.tooltip_text(this.task_of(el)));
	}

	tooltip_text(task) {
		const notes = this.notes_of(task).map(([, text]) => text);
		const was = task.change?.was;
		const lines = [
			task.name,
			this.format_range(task.start, task.end, task.point),
			was?.start &&
				__("Was {0}", [this.format_range(was.start, was.end || was.start, task.point)]),
			[task.status, ...notes].filter(Boolean).join(" · "),
		];
		return lines.filter(Boolean).join("\n");
	}

	place_tooltip(x) {
		if (!this.tooltip_el) return;
		const { top, height } = this.tooltip_el.getBoundingClientRect();
		Object.assign(this.tooltip_anchor.style, {
			left: x + "px",
			top: top + "px",
			height: height + "px",
		});
	}

	hide_tooltip() {
		this.tooltip.hide();
		this.tooltip_el = null;
	}

	/** Says why a bar whose dates can't change does not move. */
	watch_locked_drag(down, task) {
		const on_up = (up) => {
			if (Math.abs(up.clientX - down.clientX) >= 8) this.opts.on_locked_drag?.(task);
		};
		window.addEventListener("pointerup", on_up, { once: true });
	}

	/** Whether the pointer moved between the press and this click, as when dragging a locked bar. */
	was_dragged(e) {
		const [x, y] = this.pressed_at || [e.clientX, e.clientY];
		return Math.hypot(e.clientX - x, e.clientY - y) >= 4;
	}

	on_double_click(e) {
		const part = e.target.closest(".gantt-bar, .gantt-point, .gantt-label, .gantt-name");
		const task = this.task_of(part);
		if (task) this.opts.on_open?.(task);
	}

	on_keydown(e) {
		if (e.key === "Escape") return this.opts.on_escape?.();
		if (e.key !== "Enter" && e.key !== " ") return;
		const task = this.task_of(e.target.closest(".gantt-bar, .gantt-point"));
		if (!task) return;
		// Space scrolls
		e.preventDefault();
		this.opts.on_select?.(task, { keyboard: true });
	}

	/** Scrolls down to the first bar in the dates on screen, when the rows on screen have none. */
	show_first_bar() {
		const has_bar = this.bar_in_view();
		const { first, last } = this.rows_on_screen(true);
		if (this.rows.slice(first, last).some(has_bar)) return;
		const index = this.rows.findIndex(has_bar);
		if (index !== -1) this.scroll_to_row(index);
	}

	/** After a jump to a date: scrolls to the first bar that starts there, or else one that is there. */
	show_bars_at(date) {
		const index = this.bars_index(date);
		if (index !== undefined) this.scroll_to_row(index, 0, "smooth");
	}

	bars_index(date) {
		return [this.bar_in_view(date, true), this.bar_in_view(date)]
			.map((test) => this.rows.findIndex(test))
			.find((index) => index !== -1);
	}

	/** A test for rows with a bar in the dates on screen, or in those `scroll_to(date)` shows. */
	bar_in_view(date = null, starts = false) {
		const view = this.view_width();
		const left = date ? Math.max(0, this.x_of(date) - view * 0.3) : this.wrapper.scrollLeft;
		const right = left + view;
		return ({ type, task }) => {
			if (type !== "task") return false;
			const bar = this.bar_of(task);
			return bar.x < right && (starts ? bar.x >= left : bar.x + bar.width > left);
		};
	}

	show_row(id) {
		const index = this.index_by_id.get(String(id));
		if (index === undefined || this.is_row_on_screen(index)) return;
		this.scroll_to_row(index, this.wrapper.clientHeight / 3);
	}

	/** Puts a row this far below the header. */
	scroll_to_row(index, offset = 0, behavior = "auto") {
		this.wrapper.scrollTo({ top: this.row_top(index) - offset, behavior });
		this.draw_rows();
	}

	reveal(task) {
		if (!task) return;
		const bar = this.bar_of(task);
		const left = this.wrapper.scrollLeft;
		if (bar.x + bar.width < left || bar.x > left + this.view_width()) {
			this.go_to(task.start, task);
		}
	}

	set_selected(id) {
		this.selected_id = id == null ? null : String(id);
		for (const row of this.wrapper.querySelectorAll(".gantt-row")) {
			row.classList.toggle("selected", row.dataset.id === this.selected_id);
		}
		this.draw_arrows();
	}

	/** Every link in a light line, as the footer switch asks; the selected row's links show darker. */
	set_show_links(show) {
		this.show_links = show;
		this.wrapper.classList.toggle("show-links", show);
		this.draw_arrows();
	}

	/** With every link shown, the row under the pointer shows its links as the selected one does. */
	on_row_hover(e) {
		if (!this.show_links || this.drag || e.pointerType === "touch") return;
		this.set_hovered(e.target.closest(".gantt-row[data-id]")?.dataset.id ?? null);
	}

	set_hovered(id) {
		if (id === this.hovered_id) return;
		this.hovered_id = id;
		if (this.show_links) this.draw_arrows();
	}

	/**
	 * Arrows for the selected row, and the hovered one when every link shows: from what it waits
	 * for, and to what waits for it. Every other link is a light line when `show_links`.
	 */
	draw_arrows() {
		this.wrapper.querySelector(".gantt-arrows")?.remove();
		if (!this.tasks) return;
		const lit = new Set([this.selected_id]);
		if (this.show_links) lit.add(this.hovered_id);
		lit.delete(null);
		lit.delete(undefined);
		// a row in more than one group is in `tasks` more than once
		const tasks = new Set(this.tasks);
		const by_id = new Map([...tasks].map((task) => [String(task.id), task]));
		const links = [];
		for (const task of tasks) {
			for (const id of task.depends_on || []) {
				const from = by_id.get(id);
				if (!from || from === task) continue;
				const dark = lit.has(id) || lit.has(String(task.id));
				if (dark || this.show_links) links.push([from, task, !dark]);
			}
		}
		// the dark ones over the light ones
		links.sort((a, b) => b[2] - a[2]);
		const copies = new Map();
		this.rows.forEach(({ task }, index) => {
			if (task) copies.set(task, [...(copies.get(task) || []), index]);
		});
		const paths = links
			.filter(([from, to]) => copies.has(from) && copies.has(to))
			.map(([from, to, light]) => this.arrow_path(from, to, copies, light));
		if (!paths.length) return;
		const body = this.wrapper.querySelector(".gantt-body");
		body.insertAdjacentHTML(
			"beforeend",
			`<svg class="gantt-arrows" width="${this.width}" height="${this.row_top(
				this.rows.length
			)}" aria-hidden="true">${paths.join("")}</svg>`
		);
	}

	/** A row can be in more than one group: the arrow joins the two copies that are closest. */
	arrow_path(from, to, copies, light = false) {
		let [from_index, to_index] = [];
		for (const a of copies.get(from)) {
			for (const b of copies.get(to)) {
				if (
					from_index === undefined ||
					Math.abs(a - b) < Math.abs(from_index - to_index)
				) {
					[from_index, to_index] = [a, b];
				}
			}
		}
		const [from_top, to_top] = [this.row_top(from_index), this.row_top(to_index)];
		[from, to] = [this.shown(from), this.shown(to)];
		const a = this.bar_of(from);
		const b = this.bar_of(to);
		const going_up = to_top < from_top;
		const x1 = a.x + a.width - Math.min(10, a.width / 2);
		const y1 = from_top + (going_up ? 8 : this.row_height - 8);
		const x2 = b.x - (to.point ? 8 : 2);
		const y2 = to_top + this.row_height / 2;
		const clash = !light && this.overlaps(from.end, to.start);
		return `<g class="gantt-arrow ${clash ? "clash" : ""} ${light ? "light" : ""}">
			<path d="M ${x1} ${y1} V ${y2} H ${x2}" />
			<path d="M ${x2 - 5} ${y2 - 4} L ${x2} ${y2} L ${x2 - 5} ${y2 + 4}" />
		</g>`;
	}
};
