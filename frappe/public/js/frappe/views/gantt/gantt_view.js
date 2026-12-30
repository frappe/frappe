frappe.provide("frappe.views");

// a list with more rows than this loads by its dates
const SHORT_LIST = 100;
// how many rows one request adds
const BATCH = 500;
// how many rows, or groups, can be loaded together
const MAX_ROWS = 2500;
// groups start open when they have no more rows than this
const OPEN_GROUP_ROWS = 200;
// a count up to a limit can time out instead of taking long
const MAX_COUNT = 100000;
// a Link field with many values loads its groups as they are scrolled to
const GROUP_PAGE_LENGTH = 100;
// how far from today the timeline can go
const MAX_MONTHS = 1200;
// what the server takes in one request
const CALENDAR_DAYS = 800;
// how many rows the side panel lists
const PANEL_ROWS = 50;
const CHANGES_NAMES = 2500;
// how many documents load at once, for what their forms lock
const LOCK_CHECKS = 10;
// the status of the document in `gantt_statuses.stopped_with`, in each row
const LINK_STATUS = "gantt_link_status";
// the footer items each user can hide, in footer order; zoom, Today and Go to always show
const FOOTER_ITEMS = [
	{ key: "links", label: __("Dependencies switch") },
	{ key: "earlier", label: __("Late rows before these dates") },
	{ key: "without_dates", label: __("Rows without dates") },
	{ key: "color_key", label: __("Color key") },
];
const FOOTER_KEYS = new Set(FOOTER_ITEMS.map(({ key }) => key));
// by "DocType::name"; null for one without a title the user can read
const reference_titles = new Map();

const DEFAULT_FIELD_MAP = {
	start: "start",
	end: "end",
	id: "name",
	progress: "progress",
	color: "color",
	is_milestone: "is_milestone",
	depends_on: "depends_on_tasks",
};

/** Like Promise.all, but after one fails it still waits for the others. */
async function wait_for_all(promises) {
	const results = await Promise.allSettled(promises);
	const failed = results.find((result) => result.status === "rejected");
	if (failed) throw failed.reason;
}

// the colour of each state; a draft is gray with a dashed edge
const STATE_TONES = {
	late: "red",
	risk: "amber",
	active: "blue",
	planned: "gray",
	draft: "gray",
	done: "green",
	stopped: "gray",
};

// in the user's time zone, as the Gantt's Today is
const today = () => moment(frappe.datetime.get_today());
// the server keeps times in the site's time zone
const since = (day) => frappe.datetime.convert_to_system_tz(day.format("YYYY-MM-DD 00:00:00"));
const new_calendar = () => ({ holidays: {}, covered: [], busy: {}, off: {} });
const same_date = (a, b, unit) => (!a && !b) || (a && b && moment(a).isSame(moment(b), unit));

frappe.views.GanttView = class GanttView extends frappe.views.ListView {
	get view_name() {
		return "Gantt";
	}

	setup_defaults() {
		// what was saved here, by name and oldest first, while older row requests can still answer
		this.edits = new Map();
		// where the rows saved here were, until another query or Reload
		this.places = null;
		this.opening = 0;
		// how many times the page was left
		this.visit = 0;
		// the fields that a document's form locks, by name
		this.locks = new Map();
		// the last save of a document whose form can lock its fields, by name
		this.saves = new Map();
		// this is for the List's own rows
		this.virtualization_threshold = Infinity;
		return super.setup_defaults().then(() => {
			this.page_title = this.page_title + " " + __("Gantt");
			// a copy: the Calendar view reads the same settings
			this.calendar_settings = { ...(frappe.views.calendar[this.doctype] || {}) };
			this.calendar_settings.field_map = {
				...DEFAULT_FIELD_MAP,
				...(this.calendar_settings.field_map || {}),
			};

			if (typeof this.calendar_settings.gantt == "object") {
				Object.assign(this.calendar_settings, this.calendar_settings.gantt);
			}

			if (this.calendar_settings.order_by) {
				this.sort_by = this.calendar_settings.order_by;
				this.sort_order = "asc";
			} else {
				this.sort_by =
					this.view_user_settings.sort_by || this.calendar_settings.field_map.start;
				this.sort_order = this.view_user_settings.sort_order || "asc";
			}
			this.grouping = this.valid_grouping(this.view_user_settings.grouping);
			this.column_keys = this.view_user_settings.gantt_columns || [];
			this.columns_picked = !!this.view_user_settings.gantt_columns;
		});
	}

	setup_view() {}

	get_menu_items() {
		const print = {
			label: __("Print"),
			action: () => this.timeline && new frappe.views.GanttPrint(this).open(),
			condition: () => frappe.model.can_print(this.doctype),
		};
		return [print, ...super.get_menu_items()];
	}

	setup_paging_area() {
		super.setup_paging_area();
		new ResizeObserver(() => {
			this.fit_footer();
			if (this.timeline) this.set_result_height();
		}).observe(this.$paging_area[0]);
		this.$page.on("hide", () => {
			this.visit++;
			this.places = null;
			if (this.moved) this.set_moved(null);
		});
		this.refresh_button?.on("click", () => (this.places = null));
		// not measured while it was hidden
		this.$page.on("show", () => this.timeline && this.set_result_height());
		// the rows load by themselves
		this.paging_button_group.$el.remove();
		this.$paging_area.find(".btn-more").remove();
	}

	/** One row at every width: what matters least gets smaller or goes into More first. */
	fit_footer() {
		const area = this.$paging_area?.[0];
		if (!area?.offsetWidth) return;
		const { classList } = area;
		const fits = () => area.scrollWidth <= area.clientWidth;
		const notices = this.$row_buttons?.find(".gantt-row-list > *").get() || [];
		notices.forEach((notice) => (notice.hidden = false));
		classList.remove("fit-key", "fit-icons", "fit-more", "fit-zoom", "fit-links", "fit-tight");
		for (const step of ["fit-key", "fit-icons"]) if (!fits()) classList.add(step);
		while (notices.length && !fits()) {
			classList.add("fit-more");
			notices.pop().hidden = true;
			this.set_menu_label();
		}
		if (!fits()) classList.add("fit-zoom");
		if (!fits() && this.links_control) classList.add("fit-more", "fit-links");
		if (!fits()) classList.add("fit-tight");
	}

	/** The late rows stay in sight when their notice goes into the menu. */
	set_menu_label() {
		const has_room = this.$row_buttons
			.find('.gantt-row-list [data-rows="earlier"]')
			.is(":visible");
		const late = this.outside?.earlier || 0;
		const capped = !!this.count_upper_bound && late >= this.count_upper_bound;
		const label =
			late && !has_room && !capped
				? __("{0} late", [format_number(late, null, 0)])
				: __("More");
		this.$row_buttons.find(".gantt-row-menu .es-button__label").text(label);
	}

	is_field(fieldname) {
		return (
			typeof fieldname === "string" &&
			Boolean(frappe.meta.has_field(this.doctype, fieldname))
		);
	}

	get has_end_field() {
		const { start, end } = this.calendar_settings.field_map;
		return end !== start && this.is_field(end);
	}

	get progress_field() {
		const { progress } = this.calendar_settings.field_map;
		return this.is_field(progress) && !this.is_masked(progress) ? progress : null;
	}

	get date_fields() {
		const { start, end } = this.calendar_settings.field_map;
		return this.has_end_field ? [start, end] : [start];
	}

	/** Whether any document's dates can ever change, with no rule that locks them for good. */
	get dates_can_change() {
		return this.date_fields.every((fieldname) => {
			const df = frappe.meta.get_docfield(this.doctype, fieldname);
			return df && !df.read_only && !df.set_only_once && !df.is_virtual;
		});
	}

	is_datetime(fieldname) {
		return frappe.meta.get_docfield(this.doctype, fieldname)?.fieldtype === "Datetime";
	}

	is_masked(fieldname) {
		return Boolean(this.meta.masked_fields?.includes(fieldname));
	}

	/** In the user's time zone, and a day when it shows days; null when masked. */
	shown_date(fieldname, value) {
		if (this.is_masked(fieldname)) return null;
		if (!value || !this.is_datetime(fieldname)) return value;
		const { system, user } = frappe.boot.time_zone || {};
		const shown = system === user ? value : frappe.datetime.convert_to_user_tz(value);
		return this.datetime ? shown : shown.slice(0, 10);
	}

	/** The value to save for a date shown here; a field with a time keeps it when only days show. */
	saved_date(fieldname, shown, previous) {
		if (!shown) return shown;
		if (!this.is_datetime(fieldname)) return shown.slice(0, 10);
		if (!this.datetime) {
			const time = previous && frappe.datetime.convert_to_user_tz(previous).slice(11);
			shown = `${shown} ${time || "00:00:00"}`;
		}
		return frappe.datetime.convert_to_system_tz(shown);
	}

	/** Whether the user can change this field here: the server would refuse or reset it otherwise. */
	can_edit(item, fieldname) {
		const df = frappe.meta.get_docfield(this.doctype, fieldname);
		if (!df || !this.can_write || frappe.boot.read_only || item.docstatus === 2) return false;
		if (df.read_only || df.is_virtual || df.set_only_once) return false;
		if (this.is_masked(fieldname) || this.stopped_with(item)) return false;
		if (this.locked_reason && this.date_fields.includes(fieldname)) return false;
		if (this.locks.get(String(item.name))?.fieldnames.includes(fieldname)) return false;
		if (!frappe.perm.has_perm(this.doctype, df.permlevel, "write")) return false;
		return item.docstatus !== 1 || Boolean(df.allow_on_submit);
	}

	/** Why no dates change here, when the server takes them from elsewhere on each save. */
	get locked_reason() {
		return this.calendar_settings.gantt_locked;
	}

	can_change_dates(item) {
		return this.date_fields.every((fieldname) => this.can_edit(item, fieldname));
	}

	/** [link field, statuses] of `gantt_statuses.stopped_with`, when the user can read that document. */
	get stopping_link() {
		const entry = Object.entries(this.calendar_settings.gantt_statuses?.stopped_with || {})[0];
		const df = entry && frappe.meta.get_docfield(this.doctype, entry[0]);
		return df && !this.is_masked(df.fieldname) && frappe.model.can_read(df.options)
			? { df, statuses: entry[1] }
			: null;
	}

	/** Why a row can't go on, as a Job Card of a stopped Work Order; its server refuses each save. */
	stopped_with(item) {
		const link = this.stopping_link;
		const status = link && item[LINK_STATUS];
		if (!status || !link.statuses.includes(status)) return null;
		const { label, options } = link.df;
		return __("{0} is {1}", [__(label, null, this.doctype), __(status, null, options)]);
	}

	lock_rule(fieldname) {
		return frappe.meta.get_docfield(this.doctype, fieldname)?.read_only_depends_on;
	}

	/** The fields changed here that the form can lock. */
	get fields_with_rule() {
		return this.date_fields.filter((fieldname) => this.lock_rule(fieldname));
	}

	/** A rule can need the child rows, which the list doesn't have, so this loads the document. */
	async load_locks(name) {
		const with_rule = this.fields_with_rule;
		if (!with_rule.length) return [];
		// unlike frappe.db.get_doc, this keeps unsaved changes in an open form
		const asked = this.next_request();
		const doc = await this.api(
			`document/${encodeURIComponent(this.doctype)}/${encodeURIComponent(name)}`,
			{},
			"GET"
		);
		const fieldnames = with_rule.filter((fieldname) =>
			this.is_rule_met(this.lock_rule(fieldname), doc)
		);
		const before = this.locks.get(String(name));
		if (!before || asked > before.asked) {
			this.locks.set(String(name), { fieldnames, asked });
			if (String(before?.fieldnames || []) !== String(fieldnames)) this.redraw();
		}
		return fieldnames;
	}

	is_rule_met(rule, doc) {
		if (!rule.startsWith("eval:")) {
			const value = doc[rule];
			return Array.isArray(value) ? value.length > 0 : Boolean(value);
		}
		try {
			// not the last form that was open: a rule that needs its form fails, and locks nothing
			const context = { doc, parent: doc, cur_frm: null };
			return Boolean(frappe.utils.eval(rule.slice(5), context));
		} catch {
			return false;
		}
	}

	/** Saves the dates of a dragged bar; `dates` has `start` and `end` when they changed. */
	change_dates(task, dates, warning = "") {
		const item = this.get_item(task.id);
		// the row left the list during the drag
		if (!item) return this.render();
		const { start, end } = this.calendar_settings.field_map;
		const values = {};
		if (dates.start) values[start] = this.saved_date(start, dates.start, item[start]);
		if (dates.end && this.has_end_field)
			values[end] = this.saved_date(end, dates.end, item[end]);
		const previous = Object.fromEntries(
			Object.keys(values).map((fieldname) => [fieldname, item[fieldname] ?? null])
		);
		// a drag starts at the dates typed in the panel, and goes on from there
		this.side_panel?.take_values(task, values);
		this.save_dates(task, values, previous, warning);
	}

	send_values(task, values) {
		const { doctype, date_fields } = this;
		const args = { doctype, name: task.id, values, date_fields };
		return this.send_checked([{ id: task.id, name: task.name, values }], () =>
			this.request("frappe.desk.gantt.save_dates", args)
		);
	}

	/** Sends once the form locks none of the values; without any rule, at once. */
	send_checked(changes, send) {
		if (!this.fields_with_rule.length) return send();
		// after the saves before this one, which can change what a form locks
		const sent = Promise.all(changes.map(({ id }) => this.saves.get(id))).then(async () => {
			for (let i = 0; i < changes.length; i += LOCK_CHECKS) {
				const batch = changes.slice(i, i + LOCK_CHECKS);
				const found = await Promise.all(
					batch.map(({ id, values }) => this.find_locked(id, values))
				);
				found.forEach((locked, n) => {
					if (locked) this.refuse_locked(batch[n], locked);
				});
			}
			return send();
		});
		const ended = sent.catch(() => {});
		changes.forEach(({ id }) => this.saves.set(id, ended));
		return sent;
	}

	/** One of the values that the form locks, or a date that changes with them. */
	async find_locked(name, values) {
		let fieldnames = Object.keys(values);
		// dates change together, so one that is locked locks the others
		if (fieldnames.some((fieldname) => this.date_fields.includes(fieldname))) {
			fieldnames = [...new Set([...fieldnames, ...this.date_fields])];
		}
		if (!fieldnames.some((fieldname) => this.lock_rule(fieldname))) return null;
		const locks = await this.load_locks(name);
		return locks.find((fieldname) => fieldnames.includes(fieldname));
	}

	refuse_locked(task, fieldname) {
		const { label } = frappe.meta.get_docfield(this.doctype, fieldname);
		frappe.ui.toast({
			message: __("{0} was not changed", [task.name]),
			description: __("Its form locks {0}.", [__(label, null, this.doctype)]),
			type: "warning",
		});
		throw new Error(`The form locks ${fieldname}`);
	}

	/** Resolves to whether the save worked; `warning` is shown, but does not stop the save. */
	save_dates(task, values, previous, warning = "") {
		this.keep_places([task.id]);
		const edit = this.start_edit(task.id, values, previous);
		const { visit } = this;
		this.redraw();
		return this.send_values(task, values).then(
			(result) => {
				this.keep_places(result.moves.map(({ name }) => name));
				edit.done(result.doc);
				this.redraw();
				this.reload();
				this.show_saved(task, values, result, visit, warning);
				return true;
			},
			() => {
				edit.fail();
				this.redraw();
				this.reload();
				return false;
			}
		);
	}

	/** The row keeps `values` until a request sent after `done` answers; `fail` undoes them. */
	start_edit(id, values, previous) {
		// `fail` of an earlier edit changes it
		previous = { ...previous };
		const edit = { values, previous, asked: Infinity };
		const edits = this.edits.get(id) || [];
		this.edits.set(id, edits);
		edits.push(edit);
		const show = (changes) => Object.assign(this.get_item(id) || {}, changes);
		show(values);
		return {
			done: (saved) => {
				const fieldnames = Object.keys(values).filter((fieldname) => fieldname in saved);
				edit.values = Object.fromEntries(fieldnames.map((name) => [name, saved[name]]));
				edit.asked = this.next_request();
				// one that started after this one is on top
				const later = edits.slice(edits.indexOf(edit));
				show(Object.assign({}, ...later.map((edit) => edit.values)));
			},
			fail: () => {
				const later = edits.splice(edits.indexOf(edit)).slice(1);
				edits.push(...later);
				const item = this.get_item(id) || {};
				const back = {};
				for (const fieldname of Object.keys(values)) {
					const next = later.find((edit) => fieldname in edit.values);
					// the next one then goes back to before this one
					if (next) next.previous[fieldname] = previous[fieldname];
					// not over values that came in since
					else if (item[fieldname] === values[fieldname])
						back[fieldname] = previous[fieldname];
				}
				show(back);
			},
		};
	}

	/** The row with what was saved here after its request was sent. */
	with_edits(row, asked) {
		const edits = (this.edits.get(row.name) || []).filter((edit) => asked < edit.asked);
		return Object.assign(row, ...edits.map((edit) => edit.values));
	}

	reload() {
		this.last_args = null;
		this.hidden_blockers = null;
		return this.refresh();
	}

	redraw() {
		this.prepare_tasks();
		this.render();
	}

	/** `result` is from frappe.desk.gantt.save_dates; `visit` is when the save started. */
	show_saved(task, values, result, visit, warning = "") {
		const { doc, moves, hidden, others } = result;
		const dated = moves.filter((move) => this.date_fields.some((name) => name in move.new));
		const move = {
			task,
			moves,
			// those to list: progress alone is not a move
			dated,
			count: dated.length + hidden,
			hidden,
			others,
			linked: dated.filter(({ name }) => name !== doc.name).length + hidden,
			can_undo: moves.length > 0 && !hidden && !others,
		};
		if (move.count && visit === this.visit) this.set_moved(move.linked ? move : null);

		const changed = this.date_fields.filter((fieldname) => fieldname in values);
		if (changed.some((name) => !(name in doc) || !same_date(doc[name], values[name]))) {
			move.can_undo &&= move.linked > 0;
			const message = __("The dates of {0} were not changed", [task.name]);
			const reason = __("{0} sets these dates from other values.", [__(this.doctype)]);
			return this.show_move(move, message, "warning", reason);
		}
		const dates = changed.length ? this.dates_text(task, doc) : "";
		const message = dates || __("{0} saved", [task.name]);
		if (warning) {
			return this.show_move(move, message, "warning", __("Saved. Note: {0}", [warning]));
		}
		this.show_move(move, message);
	}

	dates_text(task, doc) {
		const { start, end } = this.move_dates(doc);
		if (!start) return "";
		return __("{0}: {1}", [task.name, this.timeline.format_range(start, end, task.point)]);
	}

	show_move(move, message, type, reason = "") {
		move.toast?.dismiss();
		move.toast = frappe.ui.toast({
			message,
			type,
			description: [reason, this.move_description(move)].filter(Boolean).join(" "),
			action: move.can_undo && {
				label: move.linked ? __("Undo all") : __("Undo"),
				onclick: () => this.undo(move),
			},
		});
	}

	/** How many others moved with it, and why it can't be undone. */
	move_description({ linked, hidden, others }) {
		const texts = [];
		if (linked === 1) texts.push(__("1 other moved too."));
		else if (linked) texts.push(__("{0} others moved too.", [format_number(linked, null, 0)]));
		if (hidden) {
			texts.push(__("You can't open all of them, so this can't be undone here."));
		} else if (others) {
			texts.push(__("Other documents changed too, so this can't be undone here."));
		}
		return texts.join(" ");
	}

	/** Puts back every document that the move changed, or none. */
	async undo(move) {
		if (move.undoing) return;
		move.undoing = true;
		move.toast?.dismiss();
		this.keep_places(move.moves.map(({ name }) => name));
		const edits = move.moves.map(({ name, old, new: moved }) => [
			name,
			this.start_edit(name, old, moved),
		]);
		this.set_moved(this.moved);
		try {
			const saved = await this.send_undo(move);
			edits.forEach(([name, edit]) => edit.done(saved[name]));
			this.show_undone(move);
		} catch (error) {
			edits.forEach(([, edit]) => edit.fail());
			await this.check_undo(move, error);
		}
		move.undoing = false;
		this.set_moved(this.moved);
		this.reload();
	}

	send_undo({ moves }) {
		const { doctype, date_fields } = this;
		const changes = moves.map(({ name, title, old }) => ({
			id: name,
			name: title,
			values: old,
		}));
		return this.send_checked(changes, () =>
			this.request("frappe.desk.gantt.undo_moves", { doctype, moves, date_fields })
		);
	}

	show_undone(move) {
		if (this.moved === move) this.set_moved(null);
		const { task, moves, dated, count } = move;
		const own = moves.find(({ name }) => name === task.id);
		let message = __("Undone: {0}", [(own && this.dates_text(task, own.old)) || task.name]);
		if (move.linked && count === 1) {
			message = __("{0} is back to its old dates", [dated[0].title]);
		}
		if (move.linked && count > 1) {
			message = __("All {0} are back to their old dates", [format_number(count, null, 0)]);
		}
		frappe.ui.toast({ message });
	}

	/** Without an answer, a failed Undo can have worked: this checks the saved values. */
	async check_undo(move, error) {
		const answered = !("status" in error) || (error.status >= 400 && error.status < 500);
		const rows = await this.fetch_named(move.moves.map(({ name }) => name)).catch(() => null);
		// no connection: a later Undo checks it all again
		const have = (key) =>
			!rows ||
			move.moves.every((change) => {
				const row = rows.find(({ name }) => name === change.name);
				return row && this.has_same_values(row, change[key], Object.keys(change[key]));
			});
		if (rows && !answered && have("old") && !have("new")) return this.show_undone(move);
		move.can_undo = have("new");
		if (!answered) this.show_move(move, __("Nothing was undone"), "warning");
	}

	/** Not for values that the row doesn't have. */
	has_same_values(row, values, fieldnames = this.date_fields) {
		return fieldnames.every((name) => {
			if (!(name in values) || !(name in row)) return true;
			const [a, b] = [row[name], values[name]];
			return this.date_fields.includes(name) ? same_date(a, b) : flt(a) === flt(b);
		});
	}

	/** The last move that moved others too; the marks, the list and its Undo are for this one. */
	set_moved(move) {
		this.moved = move;
		if (!this.timeline) return;
		this.redraw();
		this.side_panel.refresh_moved();
	}

	/** What fits on screen; `before` is the part of the screen left of `date`. */
	initial_screen(date = frappe.datetime.now_datetime(), before = 0.3) {
		const day_width = frappe.views.GanttTimeline.day_width(
			this.timeline?.zoom || this.get_zoom()
		);
		const name_width = frappe.is_mobile() ? 0 : 280;
		const width = (this.$result?.width() || window.innerWidth) - name_width;
		const days = Math.max(7, width / day_width);
		const time = moment(date);
		const start = (time.hours() * 60 + time.minutes()) / 1440 - days * before;
		const day = date.slice(0, 10);
		return {
			from: frappe.datetime.add_days(day, Math.floor(start)),
			to: frappe.datetime.add_days(day, Math.ceil(start + days)),
		};
	}

	get group_field() {
		return this.grouping?.levels[0].fieldname;
	}

	query_key_now() {
		return JSON.stringify([
			this.get_filters_for_args(),
			this.sort_selector?.get_sql_string(),
			this.group_field,
		]);
	}

	refresh(...args) {
		if (!this.has_start_field()) return Promise.resolve();
		return Promise.resolve()
			.then(() => this.refresh_rows(...args))
			.catch((error) => {
				if (!this.timeline) this.show_load_failed();
				throw error;
			});
	}

	refresh_rows(...args) {
		const key = this.query_key_now();
		if (key !== this.query_key) {
			this.whole = null;
			this.places = null;
			this.side_panel?.close_outside();
			this.reset_window();
			// rows that a jump hid stay hidden until others load
			this.start_window(this.window_state === "loaded" ? null : this.jump_side);
			this.query_key = key;
			this.redraw_empty();
		}
		this.retry_failed_extras();
		return this.group_field ? this.refresh_groups() : this.refresh_chunks(...args);
	}

	/** From the dates on screen, not from all that were scrolled to. */
	reset_window() {
		this.screen ||= this.initial_screen();
		this.window = this.screen_window();
	}

	/** Whether a list with this many rows loads all of them, whatever their dates. */
	fits(count) {
		return count <= SHORT_LIST;
	}

	/** A new query first asks for one row more than a short list has, from any dates. */
	check_fits(rows) {
		if (this.whole === false) return;
		this.whole = this.fits(rows.length);
		if (this.whole) return;
		this.reset_window();
		this.start_window(this.jump_side);
	}

	/** Replies for older windows are dropped; `pinned` is a row that loads with these dates. */
	start_window(side = null, pinned = null) {
		this.window_id = (this.window_id || 0) + 1;
		this.refresh_id = (this.refresh_id || 0) + 1;
		this.group_refresh_id = (this.group_refresh_id || 0) + 1;
		this.last_args = null;
		this.extended = false;
		this.pinned = pinned;
		this.seen = { ...this.screen };
		this.pinned_row = null;
		this.pinned_opened = !pinned;
		this.pinned_shown = true;
		this.chunks = this.group_field ? null : [this.new_chunk(this.window)];
		if (pinned && this.chunks) {
			this.chunks.push({ ...this.new_chunk(this.window), names: [pinned.name] });
		}
		this.group_limit = GROUP_PAGE_LENGTH;
		this.clear_nearest();
		this.outside_id = (this.outside_id || 0) + 1;
		this.set_outside(null);
		this.jump_side = side;
		this.set_window_state("loading");
	}

	/** Whether the rows of `this.window` are "loading", "loaded" or "failed". */
	set_window_state(state) {
		this.window_state = state;
		this.update_loading();
	}

	update_loading() {
		const jump = this.window_state === "loading" ? this.jump_side : null;
		this.timeline?.show_loading(this.extending || jump);
	}

	watch_rows(load) {
		const { window_id } = this;
		return load.catch((error) => {
			if (window_id === this.window_id && this.window_state === "loading") {
				this.set_window_state("failed");
				if (window_id === this.unload_id) {
					// the old rows are from other dates
					this.jump_side = "later";
					this.timeline.render({ keep_scroll: true });
				} else {
					this.redraw_empty();
				}
			}
			throw error;
		});
	}

	load_groups(opts) {
		return this.watch_rows(this.refresh_grouped(opts));
	}

	/** Not for a refresh, but it can replace one, and is then the load that draws. */
	load_other_groups(opts) {
		return this.load_groups(opts).then(() => this.nearest || this.load_nearest());
	}

	refresh_groups() {
		this.list_steps_due = true;
		this.groups_due = true;
		this.groups_failed = false;
		return this.then_nearest(wait_for_all([this.load_groups(), this.load_without_dates()]));
	}

	/** What a list does after its rows; a load that scrolling started can be the one that draws. */
	run_list_steps() {
		if (!this.list_steps_due) return;
		this.list_steps_due = false;
		this.update_url_with_filters();
		this.setup_realtime_updates();
		this.settings.refresh?.(this);
	}

	has_start_field() {
		const { start } = this.calendar_settings.field_map;
		if (frappe.meta.get_docfield(this.doctype, start)) return true;
		if (!this.config_error_shown) {
			this.config_error_shown = true;
			frappe.msgprint({
				title: __("Incorrect configuration"),
				message: __(
					"Please configure the start field for this Doctype in the controller file."
				),
				indicator: "red",
			});
		}
		return false;
	}

	refresh_chunks(...args) {
		const [first] = this.chunks;
		const { asked } = first;
		const any_dates = this.whole !== false;
		this.start = 0;
		this.page_length = first.limit;
		const rows = this.watch_rows(super.refresh(...args));
		const load = rows.then(() => {
			if (any_dates && this.whole === false) {
				// not when it was grouped meanwhile
				return this.chunks && this.refresh_chunks(...args);
			}
			const reloaded = this.chunks?.[0] === first && first.asked !== asked;
			return wait_for_all([
				reloaded &&
					this.chunks.length > 1 &&
					this.fetch_chunks(this.chunks.slice(1), undefined, first.reload),
				this.load_without_dates(),
			]);
		});
		return this.then_nearest(load);
	}

	clear_nearest() {
		this.nearest = null;
		this.nearest_id = (this.nearest_id || 0) + 1;
	}

	/** The nearest dates are only known once everything else is. */
	then_nearest(load) {
		const { window_id } = this;
		const load_id = (this.load_id = (this.load_id || 0) + 1);
		return load
			.then(() => {
				if (window_id !== this.window_id) return;
				this.load_rest();
				return this.load_nearest();
			})
			.catch((error) => {
				if (load_id === this.load_id) {
					this.without_dates_key = null;
					this.clear_nearest();
					this.redraw_empty();
				}
				// the rows with dates can be there
				if (window_id === this.window_id) this.load_rest();
				throw error;
			});
	}

	/** Also when no row is drawn, as with every group closed. */
	get has_rows() {
		return Boolean(this.data.length || (this.group_field && this.gantt_groups?.length));
	}

	/** With no rows loaded: when the last row before the screen ends, and the next one starts. */
	async load_nearest() {
		const { start } = this.calendar_settings.field_map;
		if (this.window_state !== "loaded") return;
		if (this.whole && !this.has_rows) {
			this.clear_nearest();
			this.nearest = {};
			return this.redraw_empty();
		}
		// a virtual DocType's own code gets its rows, and need not know MIN and MAX
		if (this.has_rows || this.is_masked(start) || this.meta.is_virtual) {
			return this.clear_nearest();
		}
		const nearest_id = (this.nearest_id = (this.nearest_id || 0) + 1);
		const split = this.date_limit(start, this.screen.from, "00:00:00");
		// a row with no end, or one before its start, is drawn at its start
		const find = (operator) =>
			this.find_first_and_last([this.field_filter(start, operator, split)]);
		const [before, after] = await Promise.all([find("<"), find(">=")]);
		if (nearest_id !== this.nearest_id) return;
		this.nearest = { earlier: before?.last, later: after?.first };
		this.redraw_empty();
	}

	redraw_empty() {
		if (this.timeline && !this.timeline.rows?.length) {
			this.timeline.render({ keep_scroll: true });
		}
	}

	/** What a timeline with no rows shows. */
	empty_state() {
		if (this.window_state === "loading") return null;
		if (this.window_state === "failed") {
			return this.load_failed_state(() => {
				// scrolling can have made it wider
				this.window = this.screen_window();
				const { pinned, pinned_opened, pinned_shown } = this;
				this.load_window(this.jump_side, null, pinned);
				Object.assign(this, { pinned_opened, pinned_shown });
			})[0];
		}
		// rows can be loaded and not drawn, as when only changed ones show
		const nearest = this.has_rows ? this.nearest_loaded() : this.nearest;
		const { earlier, later } = nearest || {};
		const none_without_dates =
			this.without_dates_key === this.query_key && !this.without_dates.length;
		if (nearest && !earlier && !later && none_without_dates) {
			return this.$no_result.children().clone(true)[0];
		}
		const label = (date) => this.timeline.format_days(date, date);
		const actions = [];
		if (earlier && this.can_reach(earlier)) {
			actions.push({
				label: __("Earlier: {0}", [label(earlier)]),
				icon: "chevron-left",
				onclick: () => void this.go_to_nearest(earlier, "center"),
			});
		}
		if (later && this.can_reach(later)) {
			actions.push({
				label: __("Later: {0}", [label(later)]),
				icon_right: "chevron-right",
				onclick: () => void this.go_to_nearest(later, "start"),
			});
		}
		return frappe.ui.empty_state({
			icon: "calendar",
			title: __("Nothing in these dates"),
			description: actions.length ? __("Go to the nearest one.") : "",
			actions,
		})[0];
	}

	/** The loaded rows nearest the dates seen, when none of them is shown. */
	nearest_loaded() {
		if (!this.seen) return null;
		const { from, to } = this.seen;
		const tasks = this.tasks.filter((task) => task.start && !task.hidden);
		const ends = tasks.map((task) => (task.end || task.start).slice(0, 10));
		const starts = tasks.map((task) => task.start.slice(0, 10));
		const earlier = ends
			.filter((date) => date < from)
			.sort()
			.at(-1);
		const later = starts.filter((date) => date > to).sort()[0];
		return earlier || later ? { earlier, later } : null;
	}

	go_to_nearest(date, where) {
		return this.timeline.is_drawn(date) ? this.go_to(date) : this.jump_to(date, where);
	}

	can_reach(date) {
		return this.within_limits(date) === date && this.timeline.can_reach(date);
	}

	/** Loads only the dates around `date`; `where` as for `scroll_to`. */
	jump_to(date, where, pinned) {
		const side = date < this.screen.from ? "earlier" : "later";
		this.screen = this.initial_screen(date, where === "center" ? 0.5 : 0.3);
		this.window = this.screen_window();
		return this.load_window(side, { date, where }, pinned);
	}

	/** The dates on screen, and a week more on the right. */
	screen_window() {
		const { from, to } = this.screen;
		return { from, to: frappe.datetime.add_days(to, 7) };
	}

	/** Loads `this.window` from the start; `show` as for the timeline's `render`. */
	async load_window(side, show = null, pinned = null) {
		const { timeline } = this;
		const focused = timeline.focused_part();
		this.start_window(side, pinned);
		timeline.render({ keep_scroll: true, show });
		// the throttled refresh can end before its request is sent; a failed one shows its error
		await this.refresh_now().catch(() => {});
		if (focused && document.activeElement === document.body) timeline.focus_first();
	}

	/** Shows a date, and its rows unless `rows` is false, or those of the day it names; loads its
	 * dates first when needed. */
	async go_to(date, { rows = true, pinned = null } = {}) {
		const { timeline } = this;
		const loaded = this.window_state !== "failed";
		if (loaded && timeline.is_drawn(date)) {
			if (rows) {
				const { from, to } = timeline.dates_at(date);
				this.see(from, to);
			}
			return timeline.scroll_to(date, "start", "smooth", { rows });
		}
		if (loaded && this.whole) timeline.show_date(date);
		else await this.jump_to(date, "start", pinned);
		if (rows) timeline.show_bars_at(date, rows);
	}

	/** The first and last dates the Gantt can show. */
	reach() {
		const today = frappe.datetime.get_today();
		const days = this.timeline.max_days - 1;
		return {
			first: this.within_limits(frappe.datetime.add_days(today, -days)),
			last: this.within_limits(frappe.datetime.add_days(today, days)),
		};
	}

	/** The first and last dates of the rows that the list's filters and these let through, or null. */
	async find_first_and_last(filters = []) {
		const { start } = this.calendar_settings.field_map;
		if (this.is_masked(start) || this.meta.is_virtual) return null;
		const fieldnames = this.date_fields.filter((fieldname) => !this.is_masked(fieldname));
		const [row] = await this.fetch_rows({
			doctype: this.doctype,
			fields: [
				{ MIN: start, as: "first" },
				...fieldnames.map((fieldname) => ({ MAX: fieldname, as: `last_${fieldname}` })),
			],
			filters: [
				...this.get_filters_for_args(),
				this.field_filter(start, "is", "set"),
				...filters,
			],
		});
		if (!row?.first) return null;
		const last = fieldnames.map((name) => this.shown_date(name, row[`last_${name}`]));
		return {
			first: this.shown_date(start, row.first),
			last: last.filter(Boolean).sort().at(-1),
		};
	}

	/** In December the months to come are those of the next year, when it has rows. */
	year_to_pick_from(date) {
		const [year, month] = date.split("-").map(Number);
		const next = `${year + 1}-01-01`;
		const has_rows = this.tasks.some(({ start, end }) => (end || start || "") >= next);
		return month === 12 && has_rows ? next : date;
	}

	/** Goes to a year, a month or a day; a phone picks it in a sheet. */
	go_to_button() {
		const phone = frappe.is_mobile();
		const $button = frappe.ui.button({
			label: __("Go to"),
			title: __("Go to"),
			icon: "calendar-search",
			css_class: "gantt-icon-label ms-2",
		});
		let close = null;
		const panel = () => {
			const { from, to } = this.screen;
			const date = frappe.datetime.add_days(
				from,
				frappe.datetime.get_day_diff(to, from) / 2
			);
			return new frappe.views.GanttGoTo({
				date,
				open_on: this.year_to_pick_from(date),
				...this.reach(),
				// the request has shown its error
				rows: this.find_first_and_last().catch(() => null),
				on_go: (date) => {
					close();
					this.go_to(this.timeline.edge_date(date), { rows: date });
				},
			}).$el;
		};
		if (!phone) {
			const popover = new frappe.ui.Popover({
				trigger: $button,
				content: panel,
				css_class: "calendar-date-jumper",
			});
			close = () => popover.close();
			return $button;
		}
		$button.on("click", async () => {
			if (!(await this.load_sheet("opening_go_to"))) return;
			const sheet = new frappe.ui.BottomSheet({ title: __("Go to"), content: panel });
			close = () => sheet.close();
			sheet.open();
		});
		return $button;
	}

	/** False on a second tap while the sheet's bundle loads, which would open a second sheet. */
	async load_sheet(flag) {
		if (this[flag]) return false;
		this[flag] = true;
		await frappe
			.require(["bottom_sheet.bundle.js", "bottom_sheet.bundle.css"])
			.finally(() => (this[flag] = false));
		return true;
	}

	/** The filters for the late rows before the loaded dates, or before `from`; null when none can be late. */
	late_earlier_filters(from = this.window.from) {
		const late = this.late_filters();
		if (!late) return null;
		const { start } = this.calendar_settings.field_map;
		const before = (fieldname) =>
			this.field_filter(fieldname, "<", this.date_limit(fieldname, from, "00:00:00"));
		const filters = [...this.get_filters_for_args(), ...late];
		filters.push(this.field_filter(start, "is", "set"), ...this.date_fields.map(before));
		return { filters };
	}

	field_filter(fieldname, operator, value) {
		return [this.doctype, fieldname, operator, value];
	}

	/** What `meaning_of` calls late at `time` today, as filters; null when a filter can't tell. */
	late_filters(time = "00:00:00") {
		const { start, end } = this.calendar_settings.field_map;
		const date = this.has_end_field ? end : start;
		if (this.is_masked(date)) return null;
		const filter = this.field_filter.bind(this);
		const now = this.date_limit(date, frappe.datetime.get_today(), time);
		const filters = [
			filter(date, "is", "set"),
			filter(date, "<", now),
			filter("docstatus", "!=", 2),
		];
		const statuses = this.calendar_settings.gantt_statuses;
		if (!statuses) {
			const df = frappe.meta.get_docfield(this.doctype, "status");
			return GanttView.get_option_values(df)?.includes("Overdue")
				? [...filters, filter("status", "=", "Overdue")]
				: null;
		}
		const { field = "status", done = [], stopped = [], never_late = [] } = statuses;
		if (never_late === true || typeof field === "function" || this.is_masked(field))
			return null;
		const not_late = [...done, ...stopped, ...never_late];
		filters.push(filter(field, "is", "set"));
		if (not_late.length) filters.push(filter(field, "not in", not_late));
		const link = this.stopping_link;
		// without the DocType: the count takes a linked field only so
		if (link) filters.push([`${link.df.fieldname}.status`, "not in", link.statuses]);
		return filters;
	}

	/** How many rows there are, up to `limit`; null when counting them takes too long. */
	count_rows({ filters, or_filters }, limit = this.count_upper_bound) {
		return this.api(`doctype/${encodeURIComponent(this.doctype)}/count`, {
			filters,
			or_filters,
			fields: [],
			distinct: filters.some(([doctype]) => doctype !== this.doctype),
			limit,
		});
	}

	/** Like `count_rows`; null also when the List doesn't count, if there are rows at all. */
	async count_outside(args) {
		const count = this.list_view_settings?.disable_count ? null : await this.count_rows(args);
		return count ?? ((await this.count_rows(args, 1)) === 0 ? 0 : null);
	}

	/** How many rows the loaded dates have; null when that is not known, or they are too many. */
	async count_inside() {
		const filters = this.get_filters_for_args();
		const count = await this.count_rows(this.with_dates({ filters }, this.window), MAX_COUNT);
		return count < MAX_COUNT ? count : null;
	}

	/** Counts the rows outside the loaded dates; also those in them when some are missing. */
	async load_outside() {
		const { start } = this.calendar_settings.field_map;
		const outside_id = (this.outside_id = (this.outside_id || 0) + 1);
		if (this.window_state !== "loaded") return;
		if (this.whole || this.is_masked(start) || this.meta.is_virtual) {
			return this.set_outside(null);
		}
		const count_inside =
			this.has_more &&
			!this.is_loading_rest &&
			!this.group_field &&
			!this.list_view_settings?.disable_count;
		const late = this.late_earlier_filters();
		const counts = await Promise.all([
			late ? this.count_outside(late) : 0,
			count_inside ? this.count_inside().catch(() => null) : null,
		]).catch(() => null);
		if (outside_id !== this.outside_id) return;
		// a failed request has shown its error
		const [earlier, inside] = counts || [0, null];
		this.set_outside({ earlier, inside });
	}

	set_outside(outside) {
		const { inside } = this.outside || {};
		this.outside = outside;
		this.update_row_buttons();
		// the last row says how many are missing
		if (outside && (outside.inside ?? null) !== (inside ?? null)) this.redraw();
	}

	/** The late rows before the loaded dates: latest end first, at most PANEL_ROWS. */
	fetch_outside() {
		const { start, end } = this.calendar_settings.field_map;
		const fieldname = this.has_end_field ? end : start;
		return this.fetch_rows({
			...this.get_grouped_args(),
			filters: this.late_earlier_filters()?.filters || [],
			start: 0,
			page_length: PANEL_ROWS,
			order_by: `\`tab${this.doctype}\`.\`${fieldname}\` desc`,
		});
	}

	/** For rows whose groups have to be known, so also with the field they are grouped by. */
	get_grouped_args() {
		const args = super.get_args();
		if (!this.group_field) return args;
		const column = frappe.model.get_full_column_name(this.group_field, this.doctype);
		if (!args.fields.includes(column)) args.fields = [...args.fields, column];
		return args;
	}

	/** Goes to a row outside the loaded dates, and shows it with the rows there. */
	show_outside(row, side) {
		const task = this.make_task(row);
		const last = [task.start, task.end].filter(Boolean).sort().at(-1);
		const [date, where] = side === "earlier" ? [last, "center"] : [task.start, "start"];
		// a date this far away is a mistake to fix in the form
		if (!this.can_reach(date)) return this.open_form(task);
		this.jump_to(date, where, row);
		this.pinned_shown = false;
	}

	/** Shows one of the documents that moved; one that the filters leave out opens in its form. */
	async show_moved({ name, new: moved }) {
		const task = this.tasks.find((task) => task.id === name);
		// also one in a closed group, which go_to_row opens
		if (task?.start && !task.hidden) return this.open_row(task, () => this.go_to_row(task));
		const row = await this.fetch_row(name);
		const { start } = this.move_dates(moved);
		if (row && start) this.show_outside(row, start > this.window.to ? "later" : "earlier");
		else this.open_form({ doctype: this.doctype, id: name });
	}

	/** Selects the row that was gone to, once it is drawn. */
	show_pinned() {
		const is_drawn = this.window_state === "loaded" && !this.timeline.render_waiting;
		if (this.pinned_shown || !is_drawn) return;
		const { open, mode } = this.side_panel;
		const task = this.tasks.find((task) => task.id === this.pinned.name);
		// not over a document that was opened since
		const is_replaced = open && mode === "doc";
		if (!task && !is_replaced) return;
		this.pinned_shown = true;
		if (is_replaced) return;
		this.open_row(task);
		this.timeline.show_row(task.id);
	}

	/** In the side panel; a phone only selects the row. */
	open_row(task, on_show) {
		if (!frappe.is_mobile()) return this.show_task(task, { keyboard: true, on_show });
		this.side_panel.close();
		this.timeline.set_selected(task.id);
		return on_show?.();
	}

	no_change(args) {
		const same = super.no_change(args);
		if (!same) {
			const { window_id } = this;
			this.refresh_asked = this.next_request();
			this.refresh_length = this.page_length;
			// before the rows are drawn
			args.callback = (r) =>
				window_id === this.window_id && this.check_fits(this.rows_of(r));
		}
		return same;
	}

	/** Numbers the row requests as they are sent: a reply can come after a newer one's. */
	next_request() {
		return (this.requests = (this.requests || 0) + 1);
	}

	get_args() {
		const args = super.get_args();
		const chunk = this.fetching_chunk || this.chunks?.[0];
		if (!chunk) return args;
		if (!chunk.names) return this.with_dates(args, this.whole === false ? chunk : null);
		args.filters = [...args.filters, [this.doctype, "name", "in", chunk.names]];
		return args;
	}

	/** A date and time shown here, as a filter on this field takes it. */
	date_limit(fieldname, date, time) {
		return this.is_datetime(fieldname)
			? frappe.datetime.convert_to_system_tz(`${date} ${time}`)
			: date;
	}

	/** The rows whose bars touch `range`; without one, the rows that can be drawn at all. */
	with_dates(args, range) {
		const { start, end } = this.calendar_settings.field_map;
		args.filters = [...args.filters, [this.doctype, start, "is", "set"]];
		if (!range) return args;
		const at = this.date_limit.bind(this);
		const starts_after = [this.doctype, start, ">=", at(start, range.from, "00:00:00")];
		args.filters.push([this.doctype, start, "<=", at(start, range.to, "23:59:59")]);
		if (this.has_end_field) {
			// a row with no end, or one before its start, is drawn at its start
			args.or_filters = [
				[this.doctype, end, ">=", at(end, range.from, "00:00:00")],
				starts_after,
			];
		} else {
			args.filters.push(starts_after);
		}
		return args;
	}

	/** A range scrolled to after the first load; `asked` is the request its rows came from. */
	new_chunk({ from, to }) {
		const limit = this.whole === false ? BATCH : SHORT_LIST + 1;
		return { from, to, limit, more: false, rows: [], asked: 0 };
	}

	fetch_chunk(chunk, start = 0, length = chunk.limit) {
		const asked = this.next_request();
		this.fetching_chunk = chunk;
		const call = this.get_call_args();
		this.fetching_chunk = null;
		Object.assign(call.args, { start, limit: length });
		call.freeze = false;
		return Promise.resolve(frappe.call(call)).then((r) => {
			const rows = this.rows_of(r);
			const more = r?.has_next_page ?? rows.length >= length;
			if (!start) return this.set_chunk_rows(chunk, rows, length, asked, more);
			const before = chunk.rows.length;
			chunk.rows = chunk.rows.concat(rows).uniqBy((row) => row.name);
			// a virtual DocType can send the same rows again
			chunk.more = more && chunk.rows.length > before;
			chunk.limit = start + length;
		});
	}

	set_chunk_rows(chunk, rows, length, asked, more = rows.length >= length) {
		if (asked < chunk.asked) return;
		chunk.asked = asked;
		// rows that were added after this was asked for stay
		const added = chunk.rows.slice(length);
		if (!added.length) chunk.more = more;
		chunk.rows = rows.concat(added).uniqBy((row) => row.name);
	}

	/** Then draws all chunks' rows; `reload` is the first chunk's, when this loads the others. */
	fetch_chunks(chunks, fetch = (chunk) => this.fetch_chunk(chunk), reload = null) {
		const all = this.chunks;
		return wait_for_all(chunks.map(fetch)).finally(() => {
			const [first] = all;
			// new chunks, the first load or a reload draw these rows too
			if (this.chunks === all && first.asked && first.reload === reload) {
				first.reload = null;
				this.join_chunks();
				this.redraw();
			}
		});
	}

	/** Every chunk's rows; a row in several of them is as it was asked for last. */
	join_chunks() {
		this.set_window_state("loaded");
		const latest = new Map();
		for (const chunk of [...this.chunks].sort((a, b) => a.asked - b.asked)) {
			chunk.rows.forEach((row) => latest.set(row.name, this.with_edits(row, chunk.asked)));
		}
		this.data = this.chunks
			.flatMap((chunk) => chunk.rows)
			.uniqBy((row) => row.name)
			.map((row) => latest.get(row.name));
		if (this.chunks.length > 1) this.sort_rows(this.data);
		this.data = this.in_place(this.data, null);
	}

	/** A save doesn't move these rows up or down: the user would lose them. */
	keep_places(names) {
		const names_of = (rows) => (rows || []).map((row) => row.name);
		const parts = this.group_field
			? (this.gantt_groups || []).map(({ key, rows }) => [key, names_of(rows)])
			: [[null, names_of(this.data)]];
		const saved = new Set([...(this.places?.saved || []), ...names]);
		this.places = { saved, orders: new Map(parts) };
	}

	/** `rows` with those saved here after the row they were after; `key` is their group's. */
	in_place(rows, key) {
		const order = this.places?.orders.get(key);
		if (!order) return rows;
		const { saved } = this.places;
		const by_name = new Map(rows.map((row) => [row.name, row]));
		const known = order.filter((name) => by_name.has(name));
		const moved = new Set(known.filter((name) => saved.has(name)));
		const names = rows.map((row) => row.name).filter((name) => !moved.has(name));
		known.forEach((name, i) => {
			if (!moved.has(name)) return;
			const next = known.slice(i + 1).find((name) => !moved.has(name));
			const at = i ? names.indexOf(known[i - 1]) + 1 : next ? names.indexOf(next) : 0;
			names.splice(at, 0, name);
		});
		return names.map((name) => by_name.get(name));
	}

	/** In the list's order, which each chunk has for its own rows only. */
	sort_rows(rows) {
		const { sort_by, sort_order } = this.sort_selector || this;
		const direction = sort_order === "desc" ? -1 : 1;
		const { compare } = new Intl.Collator(undefined, { sensitivity: "base" });
		const by = (fieldname) => (a, b) => {
			const [x, y] = [a[fieldname] ?? "", b[fieldname] ?? ""];
			const numbers = typeof x === "number" && typeof y === "number";
			return direction * (numbers ? x - y : compare(String(x), String(y)));
		};
		const [by_value, by_name] = [by(sort_by), by("name")];
		rows.sort((a, b) => by_value(a, b) || by_name(a, b));
	}

	/** Rows of closed groups and rows in several chunks count: a request can bring only such. */
	get room() {
		const parts = (this.group_field ? this.gantt_groups : this.chunks) || [];
		const loaded = parts.reduce((sum, { rows }) => sum + (rows?.length || 0), 0);
		return MAX_ROWS - loaded - (this.group_field ? this.opening : 0);
	}

	/** Whether the loaded dates have rows that are not loaded. */
	get has_more() {
		return Boolean(
			this.group_field
				? this.gantt_groups?.some((group) => group.open && group.more)
				: this.chunks?.some((chunk) => chunk.more)
		);
	}

	get is_loading_rest() {
		return this.loading_rest === this.window_id;
	}

	/** Loads the next rows of the loaded dates; null when there are none, or no room for them. */
	load_batch() {
		if (!this.has_more) return null;
		this.make_room(BATCH);
		const length = Math.min(BATCH, this.room);
		if (length <= 0) return null;
		if (!this.group_field) {
			const chunk = this.chunks.find((chunk) => chunk.more);
			return this.fetch_chunks([chunk], () => this.fetch_chunk(chunk, chunk.limit, length));
		}
		const group = this.gantt_groups.find((group) => group.open && group.more);
		return this.fetch_group_rows(group, group.loaded, length).then(() => this.show_groups());
	}

	/** Loads the rest of the loaded dates while there is room, and counts what is not loaded. */
	async load_rest() {
		const { window_id } = this;
		const is_busy = this.extending || this.unloading || this.is_loading_rest;
		let batch = this.window_state === "loaded" && !is_busy ? this.load_batch() : null;
		if (batch) this.loading_rest = window_id;
		this.load_outside();
		if (is_busy) return;
		const is_current = () =>
			window_id === this.window_id && !this.extending && !this.unloading;
		try {
			while (batch) {
				await batch;
				batch = is_current() ? this.load_batch() : null;
			}
		} catch {
			// the request has shown its error
		}
		const was_loading = this.loading_rest === window_id;
		if (was_loading) {
			this.loading_rest = null;
			this.load_extras();
		}
		if (!is_current() || !this.has_more) return;
		if (this.extended && this.room <= 0) return this.unload_far_dates();
		if (!was_loading) return;
		this.redraw();
		this.load_outside();
	}

	/** Loads only the dates on screen: the others make room for their rows. */
	unload_far_dates() {
		// an open document stays open
		const pinned = this.open_item || this.pinned;
		this.unloading = true;
		this.reset_window();
		const load = this.load_window(null, null, pinned);
		this.unload_id = this.window_id;
		// its group stays closed
		this.pinned_opened = true;
		return load.finally(() => {
			this.unloading = false;
			this.load_rest();
			this.timeline.report_visible();
		});
	}

	get open_item() {
		const { open, mode, task } = this.side_panel;
		return (open && mode === "doc" && this.get_item(task.id)) || null;
	}

	get can_load_groups() {
		return Boolean(
			this.group_field &&
				this.more_groups &&
				!this.groups_failed &&
				this.group_limit < MAX_ROWS
		);
	}

	/** Loads the next groups when the last ones are near the screen. */
	load_more_groups() {
		const is_busy = this.loading_more || this.extending || this.unloading;
		if (!this.can_load_groups || is_busy || this.window_state !== "loaded") return;
		const limit = this.group_limit;
		this.group_limit = Math.min(limit + GROUP_PAGE_LENGTH, MAX_ROWS);
		const load = this.load_other_groups({ same_query: true, same_dates: true });
		const refresh_id = this.group_refresh_id;
		this.loading_more = load
			.catch(() => {
				// a newer load has its own groups
				if (refresh_id !== this.group_refresh_id) return;
				// not again for each scroll; the request has shown its error
				this.group_limit = limit;
				this.groups_failed = true;
				this.redraw();
			})
			.finally(() => {
				this.loading_more = null;
				this.load_rest();
			});
	}

	/** A changed document can be in any chunk or group, so all of them load again. */
	process_document_refreshes() {
		if (!this.pending_document_refreshes.length) return;
		this.pending_document_refreshes = [];
		const route = frappe.get_route() || [];
		if (route[0] !== "List" || route[1] !== this.doctype) {
			return this.disable_realtime_updates();
		}
		// another view of this DocType is open: this one loads again when it is shown
		if (cur_list !== this) return;
		this.reload();
	}

	/** The date, or the first or last one the timeline can go to. */
	within_limits(date) {
		const today = frappe.datetime.get_today();
		const first = frappe.datetime.add_months(today, -MAX_MONTHS);
		const last = frappe.datetime.add_months(today, MAX_MONTHS);
		return date < first ? first : date > last ? last : date;
	}

	/** Loads the dates on screen that are not loaded yet, up to MAX_MONTHS from today. */
	on_visible(dates) {
		const within = (date) => this.within_limits(date);
		const [from, to] = [within(dates.from), within(dates.to)];
		this.screen = { from, to };
		this.see(from, to);
		this.load_screen_calendar();
		const is_busy = this.extending || this.unloading;
		if (is_busy || (!this.chunks && !this.group_field)) return;
		const side = from < this.window.from ? "earlier" : to > this.window.to ? "later" : null;
		if (!side) return;
		if (this.whole === false) {
			this.make_room(BATCH);
			const is_full = this.room <= 0;
			if (is_full && this.window_state === "loaded") return this.unload_far_dates();
			// groups load again together, whatever their rows take now
			if (is_full && !this.group_field) return;
		}
		const days = frappe.datetime.get_day_diff(to, from) + 7;
		const chunk =
			side === "earlier"
				? {
						from: within(frappe.datetime.add_days(from, -days)),
						to: frappe.datetime.add_days(this.window.from, -1),
				  }
				: {
						from: frappe.datetime.add_days(this.window.to, 1),
						to: within(frappe.datetime.add_days(to, days)),
				  };
		this.window = {
			from: side === "earlier" ? chunk.from : this.window.from,
			to: side === "later" ? chunk.to : this.window.to,
		};
		// the rows are from any dates, so only the timeline gets longer
		if (this.whole !== false) return this.timeline?.render({ keep_scroll: true });
		this.extending = side;
		this.extended = true;
		this.update_loading();
		let request;
		if (this.group_field) {
			request = this.load_other_groups({ same_query: true });
		} else {
			const new_chunk = this.new_chunk(chunk);
			new_chunk.limit = Math.min(BATCH, this.room);
			this.chunks.push(new_chunk);
			request = this.fetch_chunks([new_chunk]);
		}
		request.finally(() => {
			this.extending = null;
			this.update_loading();
			this.load_rest();
			this.timeline?.report_visible();
		});
	}

	/** The count is in the list's header, which is not here. */
	render_count() {}

	toggle_result_area() {
		this.$result.parent(".result-container").show();
		this.$result.show();
		this.$paging_area.show();
		this.$no_result.hide();
		this.update_row_buttons();
	}

	rows_of(r) {
		Object.assign(frappe.boot.user_info, r?.user_info);
		return r?.data || [];
	}

	/** Select and Link fields (less hidden, masked and virtual ones), Assigned To and Created By. */
	static get_groupable_fields(doctype) {
		const meta = frappe.get_meta(doctype);
		// a virtual DocType's list ignores GROUP BY
		if (meta.is_virtual) return [];
		const icons = { Select: "circle-dot", Link: "link-2" };
		const label = (fieldname) => frappe.meta.get_translated_label(doctype, fieldname);
		// a field with the user, as ToDo's, instead of assignments
		const assigned_to = frappe.views.calendar[doctype]?.field_map?.assigned_to;
		// a document's series and the one it amends say nothing about it
		const noise = ["naming_series", "amended_from"];
		const fields = meta.fields
			.filter(
				(df) =>
					icons[df.fieldtype] &&
					!df.hidden &&
					!df.is_virtual &&
					!noise.includes(df.fieldname) &&
					GanttView.can_read_field(doctype, df)
			)
			.map((df) => ({
				fieldname: df.fieldname,
				label: label(df.fieldname),
				icon:
					df.fieldtype === "Link" && df.options === "User"
						? "user-round"
						: icons[df.fieldtype],
				has_options: Boolean(GanttView.get_option_values(df)),
				suggested: Boolean(
					df.in_standard_filter || (df.fieldtype === "Select" && df.in_list_view)
				),
			}));
		if (!assigned_to) {
			fields.push({
				fieldname: "_assign",
				label: label("_assign"),
				icon: "users-round",
				suggested: true,
			});
		}
		fields.push({
			fieldname: "owner",
			label: label("owner"),
			icon: "user-round",
			suggested: true,
		});
		return fields;
	}

	get assigned_field() {
		return this.calendar_settings.field_map.assigned_to || "_assign";
	}

	get assigned_label() {
		return frappe.meta.get_translated_label(this.doctype, this.assigned_field);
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

	/** A saved grouping on a field the view can still be grouped by; null if there is none. */
	valid_grouping(grouping) {
		const level = grouping?.levels?.[0];
		const allowed = GanttView.get_groupable_fields(this.doctype).map((f) => f.fieldname);
		return allowed.includes(level?.fieldname) ? { levels: [level] } : null;
	}

	/** Group the rows, or ungroup them with null; the choice is kept for the next visit. */
	set_grouping(grouping) {
		grouping = this.valid_grouping(grouping);
		if (frappe.utils.deep_equal(grouping, this.grouping)) return Promise.resolve();
		const { group_field } = this;
		this.grouping = grouping;
		if (this.group_field !== group_field) this.gantt_groups = null;
		// a reply still on its way was asked for the old grouping
		this.refresh_id = (this.refresh_id || 0) + 1;
		this.group_refresh_id = (this.group_refresh_id || 0) + 1;
		this.update_group_button();
		this.save_view_user_settings({ grouping });
		this.last_args = null;
		return this.refresh_now();
	}

	setup_sort_selector() {
		super.setup_sort_selector();
		this.setup_group_button();
		this.setup_settings_button();
	}

	setup_settings_button() {
		if (!this.sort_selector) return;
		const $button = frappe.ui.button({
			icon: "settings",
			label: __("Settings"),
			css_class: "gantt-settings-button",
		});
		$button.find(".es-button__label").addClass("max-sm:hidden");
		$button.insertAfter(this.sort_selector.wrapper);
		new frappe.ui.Popover({
			trigger: $button,
			content: () => this.footer_settings(),
			align: "end",
		});
	}

	/** The footer items this Gantt can show, for its settings. */
	get footer_choices() {
		return FOOTER_ITEMS.filter(({ key }) => key !== "links" || this.has_links);
	}

	get default_footer_items() {
		return this.footer_choices.map(({ key }) => key);
	}

	/** The footer items the user keeps; all of them until they hide one. */
	get footer_items() {
		this.footer_choice ??= this.view_user_settings.gantt_footer ?? this.default_footer_items;
		return this.footer_choice;
	}

	shows_in_footer(key) {
		return this.footer_items.includes(key);
	}

	show_in_footer(key, show) {
		if (show === this.shows_in_footer(key)) return;
		const items = this.footer_choices
			.map((choice) => choice.key)
			.filter((item) => (item === key ? show : this.shows_in_footer(item)));
		this.footer_choice = items;
		this.save_view_user_settings({ gantt_footer: items });
		if (key === "links") this.update_links_switch();
		this.row_buttons_shown = null;
		this.update_row_buttons();
		this.update_color_key();
	}

	/** Its lines keep their state when the switch is hidden. */
	update_links_switch() {
		this.$paging_area.find(".gantt-links-switch").remove();
		const $switch = this.links_switch();
		const $row_buttons = this.$paging_area.find(".level-left > .gantt-row-buttons");
		if ($switch && $row_buttons.length) $switch.insertBefore($row_buttons);
		else if ($switch) this.$paging_area.find(".level-left").append($switch);
		this.fit_footer();
	}

	/** A switch for each footer item; a host page can show it in its own settings. */
	footer_settings() {
		const $switches = $('<div class="gantt-footer-settings">');
		this.footer_choices.forEach(({ key, label }) => {
			const control = frappe.ui.form.make_control({
				parent: $switches,
				df: {
					fieldtype: "Switch",
					fieldname: key,
					label,
					change: () => this.show_in_footer(key, !!control.get_value()),
				},
				render_input: true,
			});
			control.set_value(this.shows_in_footer(key) ? 1 : 0);
		});
		return $("<div>")
			.append(
				$('<div class="es-popover__header">').append(
					$('<div class="es-popover__title">').text(__("Show in footer"))
				),
				$switches
			)
			.get(0);
	}

	setup_group_button() {
		if (!this.sort_selector || this.meta.is_virtual) return;

		this.$group_button = frappe.ui.button({
			icon: "list-tree",
			label: __("Group"),
			css_class: "filter-button",
		});
		this.$group_button.find(".es-button__label").addClass("truncate max-sm:hidden");
		this.$group_button.append('<span class="filter-label hidden"></span>');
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
		$('<div class="gantt-group-selector flex items-center"></div>')
			.append(this.$group_button, this.$group_x_button)
			.insertBefore(this.sort_selector.wrapper);

		let editor;
		const popover = new frappe.ui.Popover({
			trigger: this.$group_button,
			content: () => (editor = this.make_group_editor()).$el,
			// opened mid enter-animation, the list would line up with a panel still scaling in
			on_open: async ({ panel }) => {
				await Promise.allSettled(panel.getAnimations().map(({ finished }) => finished));
				if (popover.panel === panel) editor.open_start();
			},
			align: "end",
			css_class: "gantt-group-editor-popover",
		});
		popover.trigger_el.removeEventListener("click", popover.ontriggerclick);
		this.$group_button[0].addEventListener("click", (e) => {
			e.preventDefault();
			frappe.is_mobile() ? this.open_group_sheet() : popover.toggle();
		});
		this.update_group_button();
	}

	update_group_button() {
		if (!this.$group_button) return;
		const label = this.grouping
			? frappe.meta.get_translated_label(this.doctype, this.group_field)
			: "";
		this.$group_button.find(".es-button__label").text(label || __("Group"));
		// a phone hides the label: the count shows it is grouped
		this.$group_button.find(".filter-label").text(1).toggleClass("hidden", !label);
		this.$group_button.attr("aria-label", label ? __("Grouped by {0}", [label]) : __("Group"));
		this.$group_button.attr("title", label ? __("Grouped by {0}", [label]) : null);
		// a phone removes the grouping from the Group sheet: the toolbar has no room for the ×
		const with_x = Boolean(label) && !frappe.is_mobile();
		this.$group_button.toggleClass("rounded-se-none rounded-ee-none", with_x);
		this.$group_x_button.toggleClass("hidden", !with_x);
	}

	async open_group_sheet() {
		if (!(await this.load_sheet("opening_group_sheet"))) return;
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
				}).$el,
		});
		sheet.open();
	}

	/** Each change applies to the view. */
	make_group_editor(opts) {
		return new frappe.views.GanttGroupEditor({
			doctype: this.doctype,
			grouping: this.grouping,
			on_change: (grouping) => this.set_grouping(grouping),
			...opts,
		});
	}

	show_load_failed() {
		this.$result.hide().parent(".result-container").hide();
		this.$paging_area.hide();
		this.$no_result
			.empty()
			.append(
				this.load_failed_state(() => {
					this.last_args = null;
					this.refresh();
				})
			)
			.show();
	}

	load_failed_state(retry) {
		return frappe.ui.empty_state({
			title: __("This list could not be loaded"),
			actions: [{ label: __("Try again"), onclick: retry }],
		});
	}

	/** `same_query` keeps the totals, and `same_dates` also the rows; open groups stay open. */
	async refresh_grouped({ same_query = false, same_dates = false } = {}) {
		const refresh_id = (this.group_refresh_id = (this.group_refresh_id || 0) + 1);
		// this can replace a refresh that is still loading
		if (this.groups_due) same_query = same_dates = false;
		this.group_helper ??= new frappe.views.GanttGroups(this);
		const [found, pinned] = await Promise.all([
			this.fetch_groups(refresh_id, same_query),
			this.pinned ? this.fetch_row(this.pinned.name) : null,
		]);
		if (!found || refresh_id !== this.group_refresh_id) return;
		const { more } = found;
		const groups = await this.add_groups_of(pinned, found);
		if (refresh_id !== this.group_refresh_id) return;
		this.pinned_row = pinned;
		const pinned_keys = pinned ? this.group_keys(pinned) : [];
		const { window_id } = this;
		const same_window = window_id === this.groups_window;
		const fits = groups.reduce((sum, group) => sum + (group.count || 0), 0) <= OPEN_GROUP_ROWS;
		groups.forEach((group) => {
			group.open = fits && !more;
			group.wanted = (same_window && this.group_of(group.key)?.loaded) || 0;
		});
		// also groups that are opened or closed, and rows that come, while these load
		const keep_old = () => {
			for (const group of groups) {
				const old = this.group_of(group.key);
				if (!old) continue;
				if (group.was_open !== old.open) group.open = old.open;
				group.was_open = old.open;
				if (!same_dates) continue;
				if (old.rows) {
					const { rows, loaded, more, asked, kept } = old;
					Object.assign(group, { rows, loaded, more, asked, kept, copied: rows });
				} else if (group.rows && group.rows === group.copied) {
					// they made room for others
					Object.assign(group, { rows: null, loaded: 0, more: false });
				}
			}
		};
		keep_old();
		if (!this.pinned_opened) {
			groups.forEach((group) => (group.open ||= pinned_keys.includes(group.key)));
		}
		let unloaded;
		const find_unloaded = () =>
			(unloaded = groups.filter((group) => group.open && !group.rows)).length;
		do {
			find_unloaded();
			const loaded = groups.reduce((sum, { rows }) => sum + (rows?.length || 0), 0);
			await this.load_group_rows(unloaded, MAX_ROWS - loaded);
			if (refresh_id !== this.group_refresh_id) return;
			keep_old();
		} while (find_unloaded());
		// in a closed group, only the row that was gone to
		const closed = groups.filter(
			({ key, open, rows }) => !open && !rows && pinned_keys.includes(key)
		);
		await Promise.all(closed.map((group) => this.fetch_group_rows(group, 0, 0)));
		if (refresh_id !== this.group_refresh_id) return;
		this.gantt_groups = groups;
		this.groups_window = window_id;
		if (!same_query) this.groups_due = false;
		this.more_groups = more;
		this.pinned_opened = true;
		this.set_window_state("loaded");
		this.before_render();
		this.show_groups();
		this.after_render();
		this.run_list_steps();
		// the request has shown its error, and the groups have their IDs
		this.load_group_titles(groups).catch(() => {});
	}

	show_groups() {
		// ungrouped, or grouped by another field, while a group's rows were loading
		if (!this.group_field || !this.gantt_groups) return;
		const rows = this.gantt_groups.flatMap((group) =>
			(group.rows || []).map((row) => this.with_edits(row, group.asked))
		);
		this.data = rows.uniqBy((row) => row.name);
		this.toggle_result_area();
		this.redraw();
	}

	/** Like frappe.xcall, but it also ends after a database timeout. */
	request(method, args, type = "POST") {
		return Promise.resolve(frappe.call({ method, args, type })).then((r) => r?.message);
	}

	/** Resolves to the `data` of a REST API v2 reply. */
	api(path, args, type = "QUERY") {
		return Promise.resolve(
			frappe.call({ url: `/api/v2/${path}`, api_version: "v2", args, type })
		).then((r) => r?.data);
	}

	/** With the titles of Link values, for the side panel and the columns. */
	get_v2_args(args) {
		return { ...super.get_v2_args(args), with_link_titles: 1 };
	}

	fetch_rows(args) {
		const url = `/api/v2/document/${encodeURIComponent(this.doctype)}`;
		const call = { url, api_version: "v2", args: this.get_v2_args(args), type: "QUERY" };
		return Promise.resolve(frappe.call(call)).then(async (r) => {
			const rows = this.rows_of(r);
			await this.load_reference_titles(rows);
			return rows;
		});
	}

	/** Without a range, in any dates; `counts` also has an empty group on another page. */
	async ask_groups(range, { values = null, limit = this.group_limit } = {}) {
		const helper = this.group_helper;
		const fieldname = this.group_field;
		const args = this.with_dates(helper.group_request(limit), range);
		if (values) args.filters.push([this.doctype, fieldname, "in", values]);
		// a Link field's empty group is counted apart, as in the List
		const empty_args =
			!values &&
			!helper.loads_at_once(fieldname) &&
			this.with_dates(
				{
					doctype: this.doctype,
					fields: [{ COUNT: "*", as: "count" }],
					filters: [
						...this.get_filters_for_args(),
						helper.filter_of({ fieldname, value: "" }),
					],
				},
				range
			);
		const [rows, [empty]] = await Promise.all([
			this.fetch_rows(args),
			empty_args ? this.fetch_rows(empty_args) : [],
		]);
		const { items, has_more } = helper.groups_of(rows, limit, GROUP_PAGE_LENGTH);
		if (empty?.count) {
			const group = { value: "", count: empty.count };
			const index = helper.empty_index(items, group, has_more);
			if (index !== -1) items.splice(index, 0, group);
		}
		const groups = items
			.filter((group) => group.count)
			.map((group) => ({ ...group, key: String(group.value) }));
		const counts = new Map(groups.map((group) => [group.key, group.count]));
		if (empty?.count) counts.set("", empty.count);
		// a row with two assignees is in two groups, so these are not added up
		const all = [...rows, empty || {}].map((row) => row.count || 0);
		return { groups, more: has_more, counts, count: all.reduce((a, b) => a + b, 0) };
	}

	/** Null when a newer refresh took over; `count` is in the loaded dates, `total` in any. */
	async fetch_groups(refresh_id, same_query) {
		const taken_over = () => refresh_id !== this.group_refresh_id;
		const by_dates = this.whole === false;
		const asked = by_dates && this.ask_groups(this.window);
		// other dates don't change the totals
		const kept = same_query && this.all_groups;
		const [all, loaded] = await Promise.all([
			kept || this.ask_groups(null, { limit: GROUP_PAGE_LENGTH }),
			asked,
		]);
		if (taken_over()) return null;
		this.all_groups = all;
		if (!by_dates) {
			this.whole = !all.more && this.fits(all.count);
			if (this.whole) {
				const groups = all.groups.map((group) => ({ ...group, total: group.count }));
				return { groups, more: false };
			}
			this.reset_window();
		}
		const inside = loaded || (await this.ask_groups(this.window));
		if (taken_over()) return null;
		if (!all.more) {
			const has_new = inside.groups.some(({ key }) => !all.counts.has(key));
			if (kept && has_new) return this.fetch_groups(refresh_id, false);
			const groups = all.groups.map((group) => ({
				...group,
				count: inside.counts.get(group.key) || 0,
				total: group.count,
			}));
			return { groups, more: false };
		}
		// with very many groups, only those in the loaded dates
		const missing = inside.groups.filter(({ key }) => !all.counts.has(key));
		if (missing.length) {
			const values = missing.map((group) => group.value);
			const rest = await this.ask_groups(null, { values, limit: values.length });
			if (taken_over()) return null;
			rest.counts.forEach((count, key) => all.counts.set(key, count));
		}
		const groups = inside.groups.map((group) => ({
			...group,
			total: all.counts.get(group.key) ?? group.count,
		}));
		return { groups, more: inside.more, counts: inside.counts };
	}

	/** The row as it is now, also in a new group; null when the filters leave it out. */
	async fetch_row(name) {
		const args = this.get_grouped_args();
		args.filters = [...args.filters, [this.doctype, "name", "=", name]];
		Object.assign(args, { start: 0, page_length: 1 });
		const [row] = await this.fetch_rows(args);
		return row || null;
	}

	/** With very many groups, a row's own groups can be among those that are not loaded yet. */
	async add_groups_of(row, { groups, counts }) {
		if (!row || !counts) return groups;
		const keys = this.group_keys(row);
		const missing = keys.filter((key) => !groups.some((group) => group.key === key));
		const values = missing.filter(Boolean);
		const added = [];
		if (missing.includes("")) {
			const total = this.all_groups.counts.get("") || 0;
			added.push({ value: "", key: "", count: counts.get("") || 0, total });
		}
		if (values.length) {
			const opts = { values, limit: values.length };
			const [inside, all] = await Promise.all([
				this.ask_groups(this.window, opts),
				this.ask_groups(null, opts),
			]);
			const with_counts = all.groups.map((group) => ({
				...group,
				count: inside.counts.get(group.key) || 0,
				total: group.count,
			}));
			added.push(...with_counts);
		}
		// at the end they would be where the next groups load
		return added.concat(groups);
	}

	group_keys(row) {
		const value = row[this.group_field];
		if (this.group_field !== "_assign") return [String(value ?? "")];
		const users = JSON.parse(value || "[]");
		return users.length ? users : [""];
	}

	/** Loads the first rows of each group, then as many as it had, while there is room. */
	load_group_rows(groups, room) {
		const take = (count) => {
			const taken = Math.max(0, Math.min(count, room));
			room -= taken;
			return taken;
		};
		const lengths = groups.map(({ count }) => take(Math.min(count, BATCH)));
		groups.forEach(({ count, wanted = 0 }, i) => {
			lengths[i] += take(Math.min(count, wanted) - lengths[i]);
		});
		const loads = [];
		let small = [];
		let small_count = 0;
		const load_small = () => {
			if (small.length) loads.push(this.fetch_small_groups(small));
			small = [];
			small_count = 0;
		};
		groups.forEach((group, i) => {
			const length = lengths[i];
			// a row can have several assignees, and no value is not one to ask for
			const is_small =
				length &&
				length === group.count &&
				length <= BATCH &&
				group.value !== "" &&
				this.group_field !== "_assign";
			if (!is_small) {
				loads.push(this.fetch_group_rows(group, 0, length));
				return;
			}
			if (small_count + length > BATCH) load_small();
			small.push(group);
			small_count += length;
		});
		load_small();
		return Promise.all(loads);
	}

	/** Loads groups that have at most BATCH rows together with one request. */
	async fetch_small_groups(groups) {
		const fetch_each = (some) =>
			Promise.all(some.map((group) => this.fetch_group_rows(group, 0, group.count)));
		if (groups.length === 1) return fetch_each(groups);
		const { group_field } = this;
		const asked = this.next_request();
		const args = this.with_dates(this.get_grouped_args(), this.whole ? null : this.window);
		const values = groups.map((group) => group.value);
		args.filters.push([this.doctype, group_field, "in", values]);
		Object.assign(args, { start: 0, page_length: BATCH });
		const rows = await this.fetch_rows(args);
		// grouped by something else, or not any more
		if (group_field !== this.group_field) return;
		const by_key = new Map(groups.map((group) => [group.key, []]));
		const others = rows.filter((row) => {
			const found = by_key.get(this.group_keys(row)[0]);
			found?.push(row);
			return !found;
		});
		for (const group of groups) {
			group.rows = by_key.get(group.key);
			group.loaded = group.rows.length;
			group.more = rows.length >= BATCH && group.loaded < group.count;
			group.asked = asked;
			this.add_kept(group, group.rows);
		}
		// the database can take values as the same that are not, as in upper and lower case
		if (others.length) {
			await fetch_each(groups.filter((group) => group.loaded < group.count));
		}
	}

	async fetch_group_rows(group, start, length) {
		const asked = this.next_request();
		const args = this.with_dates(this.get_grouped_args(), this.whole ? null : this.window);
		const { group_field: fieldname } = this;
		args.filters.push(this.group_helper.filter_of({ fieldname, value: group.value }));
		Object.assign(args, { start, page_length: length });
		const rows = length ? await this.fetch_rows(args) : [];
		// it was closed, and its rows made room for others
		if (start && group.loaded !== start) return;
		const names = new Set(rows.map((row) => row.name));
		const before = start ? group.rows : [];
		group.rows = before.filter((row) => !names.has(row.name)).concat(rows);
		group.loaded = start + rows.length;
		const is_full = rows.length >= length && group.loaded < group.count;
		// a virtual DocType can send the same rows again
		group.more = is_full && (!length || group.rows.length > before.length);
		if (!start) group.asked = asked;
		this.add_kept(group, rows);
	}

	/** The row that was gone to and that of the open document stay, also when not in the reply. */
	add_kept(group, rows) {
		const { pinned_row } = this;
		const is_pinned = pinned_row && this.group_keys(pinned_row).includes(group.key);
		for (const row of [is_pinned && pinned_row, group.kept]) {
			const is_row = ({ name }) => name === row.name;
			if (!row || rows.some(is_row)) continue;
			if (!group.rows.some(is_row)) group.rows.push(row);
			this.sort_rows(group.rows);
		}
		group.rows = this.in_place(group.rows, group.key);
	}

	/** With rows missing, how many of them are loaded; `total` is null when it is not known. */
	get partly_loaded() {
		if (!this.has_more || this.is_loading_rest || this.window_state !== "loaded") return null;
		if (this.group_field) {
			const open = this.gantt_groups.filter((group) => group.open);
			const sum = (key) => open.reduce((sum, group) => sum + (group[key] || 0), 0);
			return { shown: sum("loaded"), total: sum("count") };
		}
		const rows = this.chunks.filter((chunk) => !chunk.names).flatMap((chunk) => chunk.rows);
		const shown = rows.uniqBy((row) => row.name).length;
		const total = this.outside?.inside ?? null;
		return total !== null && total <= shown ? null : { shown, total };
	}

	more_text(left) {
		return left > 0
			? __("{0} more in these dates", [format_number(left, null, 0)])
			: __("More in these dates");
	}

	open_filters() {
		// after this click, which would close them
		setTimeout(() => this.filter_area.filter_list.filter_button.trigger("click"));
	}

	/** Also a row per group, and one that says how many are missing. */
	timeline_rows() {
		if (this.jump_side && this.window_state !== "loaded") return [];
		const fieldname = this.group_field;
		if (!fieldname) {
			const rows = this.tasks
				.filter((task) => this.is_shown(task))
				.map((task) => ({ type: "task", task }));
			const { shown, total } = this.partly_loaded || {};
			if (shown) rows.push({ type: "more", key: null, text: this.more_text(total - shown) });
			return rows;
		}
		if (!this.gantt_groups) return null;
		const tasks = new Map(this.tasks.map((task) => [String(task.id), task]));
		const rows = [];
		for (const group of this.gantt_groups) {
			const span = this.group_span(group, tasks);
			rows.push({
				type: "group",
				key: group.key,
				user:
					fieldname !== "owner" && this.group_helper.is_user_field(fieldname)
						? group.value
						: null,
				open: group.open,
				span,
				count: group.count,
				total: group.total,
				label_html: this.group_helper.label_html({
					fieldname,
					value: group.value,
					title: group.title,
					theme: this.group_theme(group, tasks),
					note: this.group_title(group),
				}),
			});
			if (!group.open) continue;
			for (const row of group.rows || []) {
				const task = tasks.get(String(row.name));
				if (this.is_shown(task)) rows.push({ type: "task", task, group: group.key });
			}
			if (group.more && !this.is_loading_rest) {
				const text = this.more_text(group.count - group.loaded);
				rows.push({ type: "more", key: group.key, text });
			}
		}
		if (this.more_groups && !this.can_load_groups) {
			rows.push({ type: "more", key: null, text: __("More groups in these dates") });
		}
		return rows;
	}

	group_title({ value }) {
		const { options } = frappe.meta.get_docfield(this.doctype, this.group_field) || {};
		return this.group_titles?.[options]?.get(value) || "";
	}

	/** The colour of a status in its rows: it can need more than the status itself. */
	group_theme({ value, rows = [] }, tasks) {
		if (this.group_field !== "status") return null;
		const label = __(value, null, this.doctype);
		return rows
			.map((row) => tasks.get(String(row.name)))
			.find((task) => task?.status === label)?.status_theme;
	}

	/** From the first start to the last end of a group's rows, in the colour of its worst row. */
	group_span(group, tasks) {
		const dated = (group.rows || [])
			.map((row) => tasks.get(String(row.name)))
			.filter((task) => task?.start && !task.bad_dates);
		if (!dated.length) return null;
		const states = dated.map((task) => task.state);
		// one thing at a time: the free time between its rows shows
		const gaps = this.group_field === this.calendar_settings.resource;
		return {
			start: dated.map((task) => task.start).sort()[0],
			end: dated
				.map((task) => task.end)
				.sort()
				.at(-1),
			state: Object.keys(frappe.views.gantt_states).find((state) => states.includes(state)),
			gaps,
			tasks: dated,
			// as a drag or an edit shows its rows; part of the rows would give a wrong number
			notes: !group.more && ((shown) => this.group_notes(shown, gaps)),
		};
	}

	/** The app's own time for a row, as it has no nights, else the time between its dates. */
	work_minutes({ start, end, values }) {
		const { gantt_minutes } = this.calendar_settings;
		return flt(values[gantt_minutes]) || moment(end).diff(start, "minutes");
	}

	/** How many rows of a group are late, and the hours left on a machine, as [kind, text]. */
	group_notes(tasks, gaps) {
		const notes = [];
		const late = tasks.filter((task) => task.state === "late").length;
		if (late) notes.push(["late", __("{0} late", [format_number(late, null, 0)])]);
		const { gantt_note: note } = this.calendar_settings;
		if (note?.total && this.is_field(note.field) && !this.is_masked(note.field)) {
			const total = tasks
				.filter((task) => !task.stopped)
				.reduce((sum, { values }) => sum + flt(values[note.field]), 0);
			if (total) notes.push(["", note.text(total)]);
		}
		if (gaps && this.datetime) {
			const minutes = tasks
				.filter((task) => !task.done && !task.stopped)
				.reduce((sum, task) => sum + this.work_minutes(task), 0);
			if (minutes) notes.push(["", __("{0} h to do", [flt(minutes / 60, 1)])]);
		}
		return notes;
	}

	/** Dates loaded ahead of the screen add their rows only once they come on screen. */
	see(from, to) {
		const seen = this.seen;
		this.seen = seen
			? { from: from < seen.from ? from : seen.from, to: to > seen.to ? to : seen.to }
			: { from, to };
		if (this.whole !== false || !this.timeline || !seen) return;
		if (seen.from === this.seen.from && seen.to === this.seen.to) return;
		const was = (task) => this.is_shown(task, seen);
		if (this.tasks.some((task) => this.is_shown(task) && !was(task))) {
			this.timeline.render({ keep_scroll: true, keep_rows: true });
		}
	}

	is_shown(task, seen = this.seen) {
		if (!task?.start || task.hidden) return false;
		if (this.whole !== false || !seen) return true;
		if (task.id === this.pinned?.name || task === this.side_panel?.task) return true;
		const end = task.end || task.start;
		return task.start.slice(0, 10) <= seen.to && end.slice(0, 10) >= seen.from;
	}

	/** Opens a loaded document and goes to its row, opening its closed groups. */
	select_task({ id }) {
		const task = this.tasks.find((task) => task.id === id);
		if (!task) return;
		this.show_task(task, { on_show: () => this.go_to_row(task) });
	}

	/** A document picked on the chart, in the side panel. */
	show_task(task, opts) {
		return this.side_panel.show(task, opts);
	}

	/** Scrolls to a row at a date it would move to. */
	async show_dates_of(task, date) {
		// also a row of a closed group
		await this.go_to_row(task);
		return this.go_to(this.timeline.edge_date(date), { rows: false });
	}

	async go_to_row(task) {
		if (this.group_field && !this.timeline.index_by_id.has(String(task.id))) {
			const closed = this.group_keys(this.get_item(task.id))
				.map((key) => this.group_of(key))
				.filter((group) => group && !group.open);
			closed.forEach((group) => (group.open = true));
			// a failed request has shown its error
			if (closed.length) await this.show_opened(closed).catch(() => {});
		}
		this.timeline.show_row(task.id);
		requestAnimationFrame(() => this.timeline.reveal(task));
	}

	/** A group of documents with only their ID, as orders, also says their title, as the customer. */
	async load_group_titles(groups) {
		const { options, fieldtype } =
			frappe.meta.get_docfield(this.doctype, this.group_field) || {};
		if (fieldtype !== "Link" || options === "User" || !frappe.model.can_read(options)) return;
		this.group_titles ||= {};
		const titles = (this.group_titles[options] ||= new Map());
		const names = groups.map(({ value }) => value).filter((name) => name && !titles.has(name));
		if (!names.length) return;
		await frappe.model.with_doctype(options);
		const { title_field, show_title_field_in_link } = frappe.get_meta(options) || {};
		// with that setting the names show already
		if (!title_field || show_title_field_in_link) return;
		names.forEach((name) => titles.set(name, null));
		const found = await this.request("frappe.desk.gantt.get_titles", {
			doctype: options,
			names,
		}).catch((error) => {
			names.forEach((name) => titles.delete(name));
			throw error;
		});
		for (const name of names)
			if (found[name] !== String(name)) titles.set(name, found[name] || null);
		this.redraw();
	}

	group_of(key) {
		return this.gantt_groups?.find((group) => group.key === key);
	}

	async toggle_group(key) {
		const group = this.group_of(key);
		if (!group) return;
		group.open = !group.open;
		await this.show_opened(group.open ? [group] : []);
	}

	async toggle_all_groups() {
		const open = !this.gantt_groups.every((group) => group.open);
		this.gantt_groups.forEach((group) => (group.open = open));
		await this.show_opened(open ? this.gantt_groups : []);
	}

	async show_opened(groups) {
		try {
			await this.load_opened(groups);
			this.show_groups();
		} finally {
			// after a failed request too: others can have waited for its room
			if (this.has_more) this.load_rest();
		}
	}

	load_opened(groups) {
		// one can have only the row that is kept in it
		const unloaded = groups.filter((group) => !group.rows || (!group.loaded && group.more));
		const sum = (count_of) => unloaded.reduce((sum, group) => sum + count_of(group), 0);
		this.make_room(sum(({ count }) => count));
		const room = Math.max(0, this.room);
		// what load_group_rows asks for: another group can be opened before it comes
		const first = ({ count, wanted = 0 }) => Math.min(count, Math.max(BATCH, wanted));
		const taken = Math.min(sum(first), room);
		this.opening += taken;
		return this.load_group_rows(unloaded, room).finally(() => (this.opening -= taken));
	}

	/** Forgets the rows of closed groups when this many more have no room. */
	make_room(count) {
		if (!this.group_field || count <= this.room) return;
		const { open_item } = this;
		for (const group of this.gantt_groups.filter((group) => !group.open)) {
			// an open document stays open
			const is_kept = group.rows?.some((row) => row.name === open_item?.name);
			const kept = is_kept ? open_item : null;
			Object.assign(group, { kept, rows: kept && [kept], loaded: 0, more: is_kept });
		}
	}

	get_fields() {
		const {
			field_map,
			gantt_statuses,
			resource,
			gantt_minutes,
			gantt_waits_for,
			gantt_reference,
		} = this.calendar_settings;
		const gantt_fields = [
			...Object.values(field_map),
			this.meta.nsm_parent_field,
			gantt_statuses?.field,
			resource,
			gantt_minutes,
			...(gantt_waits_for?.fields || []),
			gantt_reference?.doctype,
			gantt_reference?.name,
			// the rows of more than one chunk are sorted here
			this.sort_selector?.sort_by,
			...this.detail_fields().map((df) => df.fieldname),
		]
			.filter((fieldname) => this.is_field(fieldname))
			.map((fieldname) => frappe.model.get_full_column_name(fieldname, this.doctype));
		const link = this.stopping_link;
		if (link) gantt_fields.push(`${link.df.fieldname}.status as ${LINK_STATUS}`);
		return [...new Set([...super.get_fields(), ...gantt_fields])];
	}

	prepare_data(data) {
		this.answer_id = (this.answer_id || 0) + 1;
		const shown = this.data;
		super.prepare_data(data);
		if (this.chunks) {
			const [first, ...others] = this.chunks;
			const { refresh_length, refresh_asked } = this;
			const more = data?.has_next_page;
			this.set_chunk_rows(first, this.data, refresh_length, refresh_asked, more);
			// a row can have moved to another chunk: all of them are drawn together
			first.reload = others.length ? first.asked : null;
			if (others.length) this.data = shown;
			else this.join_chunks();
		}
		this.prepare_tasks();
	}

	/** Fields that the app's Gantt settings add to those of the list view. */
	get extra_fields() {
		const { gantt_due, gantt_note, gantt_fields = [] } = this.calendar_settings;
		return [gantt_due, gantt_note?.field, ...gantt_fields].filter((fieldname) =>
			this.is_field(fieldname)
		);
	}

	/** Fields of the list view a column can show, without those the bar already shows. */
	detail_fields() {
		const field_map = this.calendar_settings.field_map;
		const status = this.calendar_settings.gantt_statuses?.field || "status";
		const shown = [
			field_map.start,
			field_map.end,
			field_map.title || this.meta.title_field,
			field_map.progress,
			field_map.is_milestone,
			status,
		];
		const long = ["Text", "Small Text", "Long Text", "Text Editor", "HTML Editor", "Code"];
		return this.meta.fields.filter(
			(df) =>
				(df.in_list_view || this.extra_fields.includes(df.fieldname)) &&
				!df.hidden &&
				!shown.includes(df.fieldname) &&
				!long.includes(df.fieldtype) &&
				df.fieldtype !== "Check" &&
				!frappe.model.no_value_type.includes(df.fieldtype) &&
				GanttView.can_read_field(this.doctype, df)
		);
	}

	column_choices() {
		const { field_map } = this.calendar_settings;
		const label = (fieldname) => frappe.meta.get_translated_label(this.doctype, fieldname);
		const date_width = (fieldname) => (this.is_datetime(fieldname) ? 160 : 104);
		const date_cell = (fieldname, value, late) => {
			if (!value || this.is_masked(fieldname)) return "";
			const df = frappe.meta.get_docfield(this.doctype, fieldname);
			const text = frappe.utils.escape_html(frappe.format(value, df));
			return late ? `<span class="gantt-cell-late">${text}</span>` : text;
		};
		const choices = [];
		if (field_map.title || this.meta.title_field) {
			choices.push({
				key: "id",
				label: __("ID"),
				width: this.text_width((task) => task.id),
				html: (task) => frappe.utils.escape_html(String(task.id)),
			});
		}
		choices.push({
			key: "start",
			label: label(field_map.start),
			width: date_width(field_map.start),
			html: (task) => date_cell(field_map.start, task.values[field_map.start]),
		});
		if (this.has_end_field) {
			choices.push({
				key: "end",
				label: label(field_map.end),
				width: date_width(field_map.end),
				html: (task) =>
					!task.no_end &&
					!task.bad_dates &&
					date_cell(field_map.end, task.values[field_map.end], task.late_days > 0),
			});
		}
		choices.push(
			{
				key: "assigned",
				label: this.assigned_label,
				width: 128,
				html: (task) => this.assigned_cell(task.assigned),
			},
			{
				key: "status",
				label: __("Status"),
				width: 120,
				html: ({ status, status_theme }) =>
					status ? frappe.ui.badge.html({ label: status, theme: status_theme }) : "",
			}
		);
		if (this.progress_field) {
			choices.push({
				key: "progress",
				label: "%",
				width: 56,
				align: "end",
				html: (task) => (task.progress ? `${Math.round(task.progress)}%` : ""),
			});
		}
		for (const df of this.detail_fields()) {
			const numeric = frappe.model.is_numeric_field(df);
			choices.push({
				key: df.fieldname,
				label: __(df.label, null, this.doctype),
				width: numeric
					? 104
					: df.fieldtype === "Link"
					? Math.max(
							128,
							this.text_width((task) => task.values[df.fieldname])
					  )
					: 128,
				align: numeric ? "end" : "",
				html: (task) => {
					const value = task.values[df.fieldname];
					if (value == null || value === "") return "";
					if (df.fieldtype === "Select")
						return frappe.ui.badge.html({
							label: __(value),
							theme: frappe.utils.guess_colour(value),
						});
					if (df.fieldtype === "Rating") {
						const max = cint(df.options) || 5;
						return value ? `${flt(value * max, 1)} / ${max}` : "";
					}
					const shown =
						df.fieldtype === "Data" ? frappe.utils.escape_html(value) : value;
					const html = frappe.format(shown, df, { inline: true }, task.values);
					const text = frappe.utils.escape_html(frappe.utils.html2text(html).trim());
					return numeric ? text : `<span class="ellipsis">${text}</span>`;
				},
			});
		}
		return choices;
	}

	/** As wide as the longest ID loaded, so the digits that differ show. */
	text_width(value_of) {
		const texts = (this.tasks || []).map((task) => String(value_of(task) ?? ""));
		const longest = texts.reduce((a, b) => (b.length > a.length ? b : a), "");
		this.measure_ctx ||= document.createElement("canvas").getContext("2d");
		this.measure_ctx.font = `13px ${getComputedStyle(document.body).fontFamily}`;
		const padding = 32;
		return Math.min(
			240,
			Math.max(96, Math.ceil(this.measure_ctx.measureText(longest).width) + padding)
		);
	}

	assigned_cell(users) {
		if (!users.length) return "";
		const { fullname, image } = frappe.user_info(users[0]);
		const name =
			users.length > 1 ? `${fullname.split(" ")[0]} +${users.length - 1}` : fullname;
		return `${frappe.ui.avatar.html({
			label: fullname,
			image,
			size: "xs",
		})}<span class="ellipsis">${frappe.utils.escape_html(name)}</span>`;
	}

	make_columns_button() {
		const $button = frappe.ui.button({
			icon: "columns-3",
			variant: "ghost",
			size: "xs",
			tooltip: __("Columns"),
			css_class: "gantt-columns-button",
		});
		new frappe.ui.Popover({
			trigger: $button,
			content: () => this.columns_picker(),
			css_class: "gantt-columns-popover",
		});
		return $button[0];
	}

	columns_picker() {
		const list = document.createElement("div");
		list.className = "flex flex-col";
		for (const column of this.column_choices()) {
			const row = $(`
				<label class="gantt-columns-choice flex items-center gap-2 mb-0 px-2 py-1.5 rounded-md cursor-pointer">
					<input type="checkbox" class="shrink-0 cursor-pointer">
					<span class="text-base text-ink-gray-8 truncate"></span>
				</label>`);
			row.find("span").text(column.key === "progress" ? __("Progress") : column.label);
			row.find("input")
				.prop("checked", this.column_keys.includes(column.key))
				.on("change", (e) => {
					this.toggle_column(column.key, e.target.checked);
					update_note();
				});
			list.append(row[0]);
		}
		const note = document.createElement("div");
		note.className = "px-2 py-1.5 text-sm text-ink-gray-5";
		note.textContent = __("No room for all columns in this window");
		const update_note = () => {
			const { columns, all_columns } = this.timeline;
			note.hidden = columns.length === all_columns.length;
		};
		update_note();
		list.append(note);
		return list;
	}

	toggle_column(key, on) {
		const keys = this.column_keys.filter((k) => k !== key);
		this.column_keys = on ? [...keys, key] : keys;
		this.columns_picked = true;
		this.save_view_user_settings({ gantt_columns: this.column_keys });
		this.timeline.render({ keep_scroll: true, keep_rows: true });
	}

	/** The row's title as plain text: a field with formatting, as ToDo's, has HTML. */
	title_text(fieldname, item) {
		const value = item[fieldname];
		const { fieldtype, options } = frappe.meta.get_docfield(this.doctype, fieldname) || {};
		if (value && fieldtype === "Link")
			return frappe.utils.get_link_title(options, value) || value;
		if (!value || !["Text Editor", "HTML Editor"].includes(fieldtype)) return value;
		// a space where a paragraph or a line ends
		const html = value.replace(/<\/(?:p|div|li|h\d)>|<br[^>]*>/gi, " $&");
		return frappe.utils.html2text(html).replace(/\s+/g, " ").trim();
	}

	/** The document a row without a text of its own is about, once its title is known. */
	reference_of(item) {
		const { gantt_reference: reference } = this.calendar_settings;
		if (!reference?.is_standard(item)) return null;
		const [doctype, name] = [item[reference.doctype], item[reference.name]];
		const title = reference_titles.get(`${doctype}::${name}`);
		return title ? { doctype, name, title } : null;
	}

	/** Loads the titles `reference_of` needs; resolves to whether there are new ones. */
	async load_reference_titles(rows) {
		const { gantt_reference: reference } = this.calendar_settings;
		if (!reference) return false;
		const names_of = new Map();
		for (const row of rows) {
			const [doctype, name] = [row[reference.doctype], row[reference.name]];
			const key = `${doctype}::${name}`;
			if (!doctype || !name || reference_titles.has(key) || !reference.is_standard(row))
				continue;
			// asked once, also when the user can't read it
			reference_titles.set(key, null);
			names_of.set(doctype, [...(names_of.get(doctype) || []), name]);
		}
		const found = await Promise.all(
			[...names_of].map(async ([doctype, names]) => {
				const titles = await this.request("frappe.desk.gantt.get_titles", {
					doctype,
					names,
				}).catch(() => null);
				for (const name of names) {
					const key = `${doctype}::${name}`;
					if (titles) reference_titles.set(key, titles[name] || null);
					else reference_titles.delete(key);
				}
				return !$.isEmptyObject(titles);
			})
		);
		return found.includes(true);
	}

	/** Whether an indicator's label says `status`, which can have its own translation for the DocType. */
	is_status(label, status) {
		return [__(status), __(status, null, this.doctype)].includes(label);
	}

	/** `done`, `stopped` or `can_be_late`, from `gantt_statuses`: colours can't tell. */
	meaning_of(item, { status, no_end }) {
		if (item.docstatus === 2) return { stopped: __("Cancelled") };
		const statuses = this.calendar_settings.gantt_statuses;
		if (!statuses) return { can_be_late: this.is_status(status, "Overdue") };
		const { field = "status", done = [], stopped = [], never_late = [] } = statuses;
		if (this.is_masked(field)) return {};
		const value = typeof field === "function" ? field(item) : item[field];
		if (done.includes(value)) return { done: true };
		if (stopped.includes(value)) return { stopped: __(value, null, this.doctype) };
		const stopped_with = this.stopped_with(item);
		if (stopped_with) return { stopped: stopped_with };
		if (!value || no_end || never_late === true || never_late.includes(value)) return {};
		return { can_be_late: true };
	}

	/** Whether its start has passed while its status says that nobody has started it. */
	should_have_started(item, task) {
		const { field = "status", not_started = [] } = this.calendar_settings.gantt_statuses || {};
		return not_started.includes(item[field]) && !!task.start && task.start <= this.now;
	}

	/** Whether its status says more than that it waits to start; false when the app lists none. */
	has_been_started(item) {
		const { field = "status", not_started } = this.calendar_settings.gantt_statuses || {};
		return !!not_started && !not_started.includes(item[field]);
	}

	/** On a Gantt with times, a job starts at its time. */
	get now() {
		return this.datetime ? frappe.datetime.now_datetime() : frappe.datetime.get_today();
	}

	/** How many days its end is after the date the app says it is due. */
	days_after_due(item, task) {
		const due = this.calendar_settings.gantt_due;
		const date = this.is_field(due) && this.shown_date(due, item[due])?.slice(0, 10);
		return date ? frappe.datetime.get_day_diff(task.end?.slice(0, 10), date) : 0;
	}

	/** More to know about a row than its state, as [kind, text]. */
	notes_of(item, task) {
		const notes = [];
		const { gantt_due: due, gantt_note: note } = this.calendar_settings;
		if (this.is_field(note?.field) && !this.is_masked(note.field) && item[note.field])
			notes.push(["", note.text(item[note.field])]);
		if (task.done || task.stopped || task.bad_dates) return notes;
		if (task.state === "risk" && this.should_have_started(item, task))
			notes.push(["warning", __("should have started")]);
		const days = this.days_after_due(item, task);
		if (days > 0) {
			const label = frappe.meta.get_translated_label(this.doctype, due);
			notes.push(["warning", __("ends {0}d after {1}", [days, label])]);
		}
		return notes;
	}

	/** The row as it would be at other dates: its colour, notes and days off. */
	task_at(task, start, end) {
		const { field_map } = this.calendar_settings;
		const item = { ...task.values };
		const set = (fieldname, shown) =>
			(item[fieldname] = this.saved_date(fieldname, shown, item[fieldname]));
		set(field_map.start, start);
		if (this.has_end_field && (item[field_map.end] || end !== start)) set(field_map.end, end);
		const at = this.make_task(item);
		at.full_name = task.full_name;
		at.depends_on = task.depends_on;
		const blocker = task.waits_for_late;
		if (blocker && this.timeline.shown(blocker).state === "late")
			this.set_at_risk(at, blocker);
		return at;
	}

	/** One state per row, and its colour means the same on every Gantt. */
	state_of(item, task) {
		if (task.stopped) return "stopped";
		if (task.done) return "done";
		// a job card stays a draft while the work runs, and shows its own status then
		const { field, never_late } = this.calendar_settings.gantt_statuses || {};
		if (
			this.meta.is_submittable &&
			item.docstatus === 0 &&
			(!frappe.listview_settings[this.doctype]?.has_indicator_for_draft ||
				(typeof field === "function" && field(item) === "Draft"))
		) {
			return "draft";
		}
		if (task.overdue) return "late";
		// where nothing can be late, a row is over once its dates have passed, like an approved leave
		const is_final =
			item.docstatus === 1 || (!this.meta.is_submittable && never_late === true);
		const is_over = is_final && task.has_ended && !task.no_end;
		if (is_over && !Array.isArray(never_late)) return "done";
		if (this.should_have_started(item, task) || this.days_after_due(item, task) > 0)
			return "risk";
		if (!task.start) return "planned";
		// on its day, a single date that can be late is not in progress, only due
		const is_due = task.point && task.can_be_late;
		const has_begun = is_due
			? task.start.slice(0, 10) < frappe.datetime.get_today()
			: task.start <= this.now;
		return has_begun ? "active" : "planned";
	}

	/** For an app that tells the order of the rows itself; else without a group's own subtasks. */
	set_waits_for(tasks, hidden = this.hidden_tasks || []) {
		const { gantt_waits_for } = this.calendar_settings;
		if (!gantt_waits_for) return this.drop_subtasks(tasks, hidden);
		const loaded = new Set(tasks.map(({ id }) => id));
		tasks = [...tasks, ...hidden.filter(({ id }) => !loaded.has(id))];
		const waits_for = gantt_waits_for.of(tasks.map(({ values }) => values));
		for (const task of tasks) task.depends_on = waits_for[task.id] || [];
	}

	/** A group in a tree can list its own rows in its Depends On, but runs over them, not after. */
	drop_subtasks(tasks, hidden) {
		const parent_field = this.meta.nsm_parent_field;
		if (!parent_field) return;
		const blockers = [...(this.hidden_blockers?.values() || [])].filter(Boolean);
		const parent_of = new Map(
			[...tasks, ...hidden, ...blockers].map(({ id, values }) => [
				String(id),
				values[parent_field],
			])
		);
		for (const task of tasks)
			task.depends_on = task.depends_on?.filter((id) => parent_of.get(id) !== task.id);
	}

	prepare_tasks() {
		this.tasks = this.data.map((item) => this.make_task(item));
		this.set_waits_for(this.tasks);
		this.others = null;
		this.add_ids_to_repeats(this.tasks);
		this.mark_at_risk(this.tasks);
		this.load_hidden_blockers();
		this.load_user_names();
		this.load_reference_titles(this.data).then((has_new) => has_new && this.redraw());
	}

	/** A list request sends names only for assignments: an `assigned_to` field needs its own. */
	load_user_names() {
		if (!this.calendar_settings.field_map.assigned_to) return;
		this.asked_users ||= new Set();
		const users = new Set(
			this.tasks
				.flatMap((task) => task.assigned)
				.filter((user) => !frappe.boot.user_info[user] && !this.asked_users.has(user))
		);
		if (!users.size) return;
		users.forEach((user) => this.asked_users.add(user));
		frappe
			.xcall(
				"frappe.desk.form.load.get_user_info_for_viewers",
				{ users: [...users] },
				"QUERY"
			)
			.then(
				(info) => {
					frappe.update_user_info(info);
					this.redraw();
				},
				() => users.forEach((user) => this.asked_users.delete(user))
			);
	}

	/** The full name of rows with the same title has their ID; whether there are any. */
	add_ids_to_names(tasks) {
		// a random name tells the user nothing
		if (this.meta.autoname === "hash") return false;
		const count = new Map();
		for (const task of tasks) count.set(task.name, (count.get(task.name) || 0) + 1);
		let repeats = false;
		for (const task of tasks) {
			if (count.get(task.name) < 2 || task.name === String(task.id)) continue;
			task.full_name = `${task.name} · ${task.id}`;
			repeats = true;
		}
		return repeats;
	}

	/** Rows with the same title, as Job Cards of one operation, show their ID. */
	add_ids_to_repeats(tasks) {
		if (
			this.add_ids_to_names(tasks) &&
			this.calendar_settings.id_column !== false &&
			!this.columns_picked &&
			!this.column_keys.length &&
			this.column_choices()[0]?.key === "id"
		)
			this.column_keys = ["id"];
	}

	/** Waiting for a late row puts a row at risk, also when filters leave that row out. */
	mark_at_risk(tasks, hidden = this.hidden_tasks || []) {
		const late = new Map(
			[...tasks, ...hidden, ...(this.hidden_blockers?.values() || [])]
				.filter((task) => task?.state === "late")
				.map((task) => [String(task.id), task])
		);
		if (!late.size) return;
		for (const task of tasks) {
			const blocker = task.depends_on?.map((id) => late.get(id)).find(Boolean);
			if (blocker) this.set_at_risk(task, blocker);
		}
	}

	set_at_risk(task, blocker) {
		if (!["active", "planned", "risk"].includes(task.state)) return;
		task.state = "risk";
		task.tone = STATE_TONES.risk;
		task.waits_for_late = blocker;
	}

	/** The rows that loaded rows wait for, which the filters or dates leave out. */
	load_hidden_blockers() {
		if (!this.has_links) return;
		this.hidden_blockers ||= new Map();
		const loaded = new Set(this.tasks.map((task) => String(task.id)));
		const names = new Set();
		for (const task of this.tasks) {
			if (!["active", "planned"].includes(task.state)) continue;
			for (const id of task.depends_on || []) {
				if (!loaded.has(id) && !this.hidden_blockers.has(id)) names.add(id);
			}
		}
		if (!names.size) return;
		const asked = [...names].slice(0, PANEL_ROWS);
		const parent_field = this.meta.nsm_parent_field;
		// asked once, also when it is not found
		asked.forEach((id) => this.hidden_blockers.set(id, null));
		this.fetch_tasks(asked).then(
			(tasks) => {
				for (const task of tasks) this.hidden_blockers.set(String(task.id), task);
				if (tasks.some((task) => task.state === "late" || task.values[parent_field]))
					this.redraw();
			},
			() => asked.forEach((id) => this.hidden_blockers.delete(id))
		);
	}

	/** Rows that hold the same resource in the dates loaded, whatever the filters. */
	other_tasks(task) {
		const { resource } = this.calendar_settings;
		this.load_others(task, task.start, task.end);
		return (resource && this.others?.get(task.values?.[resource])?.tasks) || [];
	}

	/** Loads them for these dates too; a promise while they load, else null. */
	load_others(task, start, end) {
		const { resource } = this.calendar_settings;
		const value = resource && this.is_field(resource) && task.values?.[resource];
		if (!value || !start || !end) return null;
		const { window } = this;
		const [first, last] = [start.slice(0, 10), end.slice(0, 10)];
		const from = first < window.from ? first : window.from;
		const to = last > window.to ? last : window.to;
		this.others ||= new Map();
		const known = this.others.get(value);
		if (known && known.from <= from && known.to >= to) return known.loading;
		const args = super.get_args();
		args.filters = [[this.doctype, resource, "=", value]];
		Object.assign(this.with_dates(args, { from, to }), { start: 0, page_length: BATCH });
		const others = { from, to, tasks: known?.tasks || [] };
		this.others.set(value, others);
		others.loading = this.fetch_rows(args).then(
			(rows) => {
				others.loading = null;
				others.tasks = rows.map((row) => this.make_task(row));
			},
			// asked again with the rows, not with each change in the panel
			() => (others.loading = null)
		);
		return others.loading;
	}

	/** Documents that may not be loaded, whatever the filters. */
	fetch_named(names) {
		const args = super.get_args();
		args.filters = [[this.doctype, "name", "in", names]];
		Object.assign(args, { start: 0, page_length: names.length });
		return this.fetch_rows(args);
	}

	fetch_tasks(names) {
		return this.fetch_named(names).then((rows) => rows.map((row) => this.make_task(row)));
	}

	/** Whether rows can wait for other rows: the DocType has the field for it. */
	get has_links() {
		return this.is_field(this.calendar_settings.field_map.depends_on);
	}

	/** The ones that wait for this one, also those the filters or dates leave out. */
	async fetch_dependents(task) {
		if (!this.has_links) return [];
		const id = String(task.id);
		const fieldname = this.calendar_settings.field_map.depends_on;
		const args = super.get_args();
		args.filters = [[this.doctype, fieldname, "like", `%${id}%`]];
		const group = task.values[this.meta.nsm_parent_field];
		Object.assign(args, { start: 0, page_length: 50 });
		const rows = await this.fetch_rows(args);
		return rows
			.map((row) => this.make_task(row))
			.filter((task) => task.depends_on?.includes(id) && String(task.id) !== group);
	}

	make_task(item) {
		const { field_map } = this.calendar_settings;
		const { progress } = field_map;
		const about = this.reference_of(item);
		// the ID has its own column
		const label =
			about?.title ||
			(field_map.title && this.title_text(field_map.title, item)) ||
			(this.meta.title_field && this.title_text(this.meta.title_field, item)) ||
			item.name;
		const start = this.shown_date(field_map.start, item[field_map.start]);
		const r = {
			start,
			end:
				(this.has_end_field && this.shown_date(field_map.end, item[field_map.end])) ||
				start,
			name: label,
			id: item[field_map.id],
			doctype: this.doctype,
			progress:
				typeof progress === "function"
					? progress(item)
					: progress && !this.is_masked(progress)
					? item[progress]
					: 0,
		};

		if (field_map.depends_on) {
			r.depends_on = String(item[field_map.depends_on] || "")
				.split(/[,\n]/)
				.map((name) => name.trim())
				.filter(Boolean);
		}
		const color = item[field_map.color];
		if (frappe.ui.color.validate_hex(color)) r.custom_class = `color-${color.slice(1)}`;
		if (field_map.is_milestone && item[field_map.is_milestone]) r.point = true;
		if (field_map.start === field_map.end) r.point = true;
		if (about) r.about = about;
		[r.status, r.status_theme] = frappe.get_indicator(item, this.doctype) || [];
		r.no_end = this.has_end_field && !item[field_map.end];
		r.bad_dates = !!r.start && moment(r.end).isBefore(moment(r.start));
		const { done, stopped, can_be_late } = this.meaning_of(item, r);
		r.done = done;
		r.stopped = stopped;
		r.can_be_late = can_be_late;
		const can_end_late =
			can_be_late && !!r.end && !r.bad_dates && !this.is_masked(field_map.end);
		r.late_days = can_end_late
			? frappe.datetime.get_day_diff(frappe.datetime.get_today(), r.end.slice(0, 10))
			: 0;
		// on a Gantt with times, a job ends at its time
		const has_times = this.datetime && / (?!00:00(:00)?$)/.test(r.end);
		r.has_ended =
			!!r.end &&
			(has_times
				? r.end < frappe.datetime.now_datetime()
				: r.end.slice(0, 10) < frappe.datetime.get_today());
		r.overdue = can_end_late && r.has_ended;
		r.state = this.state_of(item, r);
		r.notes = this.notes_of(item, r);
		r.late_status = this.has_been_started(item) ? r.status : "";
		r.tone = STATE_TONES[r.state];
		// a field with the user, as ToDo's, instead of assignments
		r.assigned = field_map.assigned_to
			? [item[field_map.assigned_to]].filter(Boolean)
			: JSON.parse(item._assign || "[]");
		r.values = item;
		r.change = this.change_of(item, r);
		Object.assign(r, this.days_off_of(r));
		r.hidden = !!this.compare?.only_changed && !!this.changes && !r.change;
		r.editable = this.can_change_dates(item);
		r.resizable = r.editable && this.has_end_field && !r.point;
		return r;
	}

	render_header() {}

	set_result_height() {
		if (!this.$page.is(":visible")) return;
		if (!frappe.is_mobile()) {
			// measuring lets the timeline and the panel grow to all they hold, which loses their scroll
			const boxes = this.$result.find(".gantt-timeline, .gantt-panel-body").get();
			const tops = boxes.map((box) => box.scrollTop);
			super.set_result_height();
			this.$result.css("height", this.$result.parent()[0].style.height);
			boxes.forEach((box, i) => tops[i] && (box.scrollTop = tops[i]));
			return;
		}
		// a phone lets list rows flow in the page, but the timeline scrolls sideways in its own box
		const container = this.$result.parent(".result-container")[0];
		const top = container.getBoundingClientRect().top + window.scrollY;
		const nav = document.querySelector(".desk-mobile-nav")?.offsetHeight || 0;
		const below = Math.round(top + nav + this.$paging_area[0].offsetHeight);
		container.style.height = `max(320px, calc(100dvh - ${below}px))`;
		this.$result.css("height", "100%");
	}

	get datetime() {
		return this.is_datetime(this.calendar_settings.field_map.start);
	}

	get zooms() {
		return this.datetime ? ["Hour", "Day", "Week", "Month"] : ["Day", "Week", "Month"];
	}

	get_zoom() {
		const saved = this.view_user_settings.gantt_view_mode;
		const zoom = { "Quarter Day": "Hour", "Half Day": "Hour", Year: "Month" }[saved] || saved;
		return this.zooms.includes(zoom) ? zoom : "Day";
	}

	render() {
		const field_map = this.calendar_settings.field_map;
		const can_add = this.can_create && !frappe.boot.read_only;
		if (!this.timeline) {
			this.layout = document.createElement("div");
			this.layout.className = "gantt-layout";
			const main = document.createElement("div");
			main.className = "gantt-main";
			this.layout.append(main);
			this.$result[0].replaceChildren(this.layout);
			this.timeline = new frappe.views.GanttTimeline({
				parent: main,
				tasks: this.tasks,
				zoom: this.get_zoom(),
				datetime: this.datetime,
				column_label: __(this.doctype),
				on_open: (task) => this.open_form(task),
				on_select: (task, opts) => this.show_task(task, opts),
				on_locked_drag: (task) =>
					frappe.show_alert({
						message: this.side_panel.lock_text(task.values),
						indicator: "orange",
					}),
				on_escape: () => this.close_panel(),
				on_add: can_add
					? (date) =>
							this.make_new_doc({
								[field_map.start]: this.saved_date(field_map.start, date),
							})
					: null,
				get_range: () => this.window,
				go_to: (date, task) => this.go_to(date, { rows: false, pinned: task?.values }),
				get_covered_width: () => this.side_panel?.covered_width(),
				on_change: (task, dates, warning) => this.change_dates(task, dates, warning),
				resource: this.calendar_settings.resource,
				keep_working_days: this.calendar_settings.gantt_keep_working_days !== false,
				show_links: this.has_links && !!this.view_user_settings.gantt_show_links,
				find_task: (id) => this.hidden_blockers?.get(String(id)),
				other_tasks: (task) => this.other_tasks(task),
				hidden_tasks: () => this.hidden_tasks || [],
				task_at: (task, start, end) => this.task_at(task, start, end),
				on_visible: (dates) => this.on_visible(dates),
				get_rows: () => this.timeline_rows(),
				get_empty: () => this.empty_state(),
				get_calendar: () => this.calendar,
				load_calendar: (from, to) => this.load_calendar(from, to),
				on_toggle_group: (key) => this.toggle_group(key),
				on_toggle_all: () => this.toggle_all_groups(),
				on_end: () => this.load_more_groups(),
				on_late_draw: () => this.after_draw(),
				moves_waiting: this.calendar_settings.gantt_moves_waiting,
				on_filter: () => this.open_filters(),
				get_columns: () =>
					this.column_choices().filter(({ key }) => this.column_keys.includes(key)),
				columns_button: this.make_columns_button(),
			});
			this.side_panel = new frappe.views.GanttSidePanel({ view: this, parent: this.layout });
			// the panel opened under the pointer after the first click
			this.layout.addEventListener("dblclick", (e) => {
				const { just_opened, task } = this.side_panel;
				if (just_opened && task && !main.contains(e.target)) this.open_form(task);
			});
			this.timeline.render();
		} else {
			if (!this.layout.isConnected) this.$result[0].replaceChildren(this.layout);
			const keep_rows = Boolean(
				this.extending || this.unloading || this.loading_more || this.is_loading_rest
			);
			this.timeline.set_tasks(this.tasks, { keep_rows });
		}
		this.side_panel.refresh();
		// each batch would ask for those of every row again
		if (!this.is_loading_rest) this.load_extras();
		this.setup_view_mode_buttons();
		this.update_row_buttons();
		this.update_color_key();
		this.set_colors();
		this.set_result_height();
		this.after_draw();
	}

	after_draw() {
		const is_new = this.window_state === "loaded" && this.opened_window !== this.window_id;
		if (this.whole && is_new && !this.timeline.render_waiting) {
			this.opened_window = this.window_id;
			this.timeline.show_first_bar();
		}
		this.show_pinned();
	}

	/** From the timeline: the desk's own Escape then takes the focus off the row. */
	close_panel() {
		if (!this.side_panel.open) return;
		const focused = this.timeline.focused_part();
		this.side_panel.request_close();
		if (!this.side_panel.open) setTimeout(() => this.timeline.restore_focus(focused));
	}

	open_form(task) {
		frappe.set_route("Form", task.doctype, task.id);
	}

	/** Rows that can't be drawn yet: the button in the footer shows how many, the panel lists them. */
	load_without_dates() {
		const args = super.get_args();
		const { start } = this.calendar_settings.field_map;
		args.filters = [...args.filters, [this.doctype, start, "is", "not set"]];
		const title_field = this.calendar_settings.field_map.title || this.meta.title_field;
		const end_field = this.has_end_field && this.calendar_settings.field_map.end;
		const fields = ["name", "docstatus", title_field, end_field]
			.filter((fieldname) => fieldname && this.is_queryable_field(fieldname, this.doctype))
			.map((fieldname) => frappe.model.get_full_column_name(fieldname, this.doctype));
		Object.assign(args, {
			fields,
			start: 0,
			page_length: PANEL_ROWS,
			order_by: `\`tab${this.doctype}\`.modified desc`,
		});
		const asked = this.next_request();
		const { query_key } = this;
		return this.fetch_rows(args).then((rows) => {
			if (asked < this.without_dates_asked) return;
			this.without_dates_asked = asked;
			this.without_dates_key = query_key;
			// "From today" can have given one a date since
			const unsaved = rows.filter((row) => !this.with_edits(row, asked)[start]);
			const list = unsaved.map((row) => ({
				name: row.name,
				title: (title_field && this.title_text(title_field, row)) || row.name,
				end: row[end_field] || null,
				editable: this.can_change_dates(row),
			}));
			this.set_without_dates(list);
		});
	}

	set_without_dates(rows) {
		this.without_dates = rows;
		this.update_row_buttons();
		if (this.side_panel?.mode === "without_dates") this.side_panel.show_without_dates(rows);
	}

	/** What the footer offers for the rows that are not drawn. */
	row_choices(in_menu = false) {
		const { earlier = 0 } = this.outside || {};
		const choices = [];
		const partly = in_menu && this.partly_loaded;
		if (partly) {
			const { shown, total } = partly;
			choices.push({
				key: "missing",
				label:
					total === null
						? __("More here: use a filter")
						: __("{0} more here: use a filter", [
								format_number(total - shown, null, 0),
						  ]),
				icon: "list-filter",
				onclick: () => this.open_filters(),
			});
		}
		if (earlier !== 0) {
			const capped = !!this.count_upper_bound && earlier >= this.count_upper_bound;
			const number = format_number(capped ? earlier - 1 : earlier, null, 0);
			const label =
				earlier === null
					? __("Late earlier")
					: __("{0} late earlier", [capped ? `${number}+` : number]);
			choices.push({
				key: "earlier",
				label,
				icon: "chevron-left",
				onclick: () => this.side_panel.show_outside("earlier", label),
			});
		}
		const { length } = this.without_dates || [];
		if (length) {
			choices.push({
				key: "without_dates",
				label: __("{0} without dates", [length >= PANEL_ROWS ? `${PANEL_ROWS}+` : length]),
				icon: "calendar-off",
				onclick: () => this.side_panel.show_without_dates(this.without_dates),
			});
		}
		if (this.moved) {
			const choice = {
				key: "moved",
				label: this.moved_title(),
				icon: "list-tree",
				onclick: () => this.side_panel.show_moved(),
			};
			if (in_menu) choices.unshift(choice);
			else choices.push(choice);
		}
		return choices.filter(({ key }) => !FOOTER_KEYS.has(key) || this.shows_in_footer(key));
	}

	moved_title() {
		return __("{0} moved", [format_number(this.moved.count, null, 0)]);
	}

	update_row_buttons() {
		if (!this.$paging_area || !this.timeline) return;
		const choices = this.row_choices();
		const missing_text = this.missing_text();
		const labels = choices.map(({ key, label }) => [key, label]);
		const shown = JSON.stringify([labels, missing_text]);
		if (shown === this.row_buttons_shown) return;
		this.row_buttons_shown = shown;
		const focused = this.$row_buttons?.find(":focus").attr("data-rows");
		this.$row_buttons?.remove();
		const $list = $('<div class="gantt-row-list">').append(
			choices.map((choice) => this.row_button(choice)),
			missing_text &&
				$(
					'<span class="gantt-missing ms-2 text-sm text-ink-gray-5" data-rows="missing">'
				).text(missing_text)
		);
		this.$row_buttons = $('<div class="gantt-row-buttons ms-2">').append(
			$list,
			this.row_menu()
		);
		this.$paging_area.find(".level-left").append(this.$row_buttons);
		this.fit_footer();
		if (focused) this.focus_row_button(focused);
	}

	/** The states, in the app's words where it has its own for them. */
	get states() {
		const { labels = {}, meanings = {} } = this.calendar_settings.gantt_statuses || {};
		return Object.fromEntries(
			Object.entries(frappe.views.gantt_states).map(([key, state]) => [
				key,
				// the general meaning is about tasks
				labels[key]
					? { ...state, label: labels[key], meaning: meanings[key] || "" }
					: state,
			])
		);
	}

	/** Whether each row is a diamond, as its start is its end. */
	get has_one_date() {
		const { start, end } = this.calendar_settings.field_map;
		return start === end;
	}

	/** Diamonds say nothing new on a Gantt that draws each row as one. */
	has_milestones(tasks) {
		return !this.has_one_date && tasks.some((task) => task.point);
	}

	/** What the colours on screen mean; a colour picked in the document's colour field has none. */
	update_color_key() {
		if (!this.shows_in_footer("color_key")) {
			this.color_key_shown = null;
			this.$paging_area?.find(".gantt-color-key, .gantt-color-key-btn").remove();
			return this.fit_footer();
		}
		const STATES = this.states;
		const tasks = this.tasks.filter((task) => this.is_shown(task));
		const shown = new Set(
			tasks
				.filter((task) => !task.custom_class?.startsWith("color-"))
				.map((task) => task.state)
		);
		const states = Object.keys(STATES).filter((state) => shown.has(state));
		if (tasks.some((task) => task.progress > 0 && task.progress < 100 && !task.point))
			states.push("progress");
		if (tasks.some((task) => task.busy?.length || task.off?.length)) states.push("off");
		if (this.has_milestones(tasks)) states.push("milestone");
		const is_points = this.has_one_date;
		if (this.timeline?.show_links) states.push("link");
		const key = states.join();
		if (key === this.color_key_shown) return;
		this.color_key_shown = key;
		this.$paging_area.find(".gantt-color-key, .gantt-color-key-btn").remove();
		if (!states.length) return this.fit_footer();
		const KEYS = {
			...STATES,
			progress: {
				label: __("Done part"),
				meaning: __("The darker part of a bar is how much of it is done"),
			},
			off: {
				label: __("Days off"),
				meaning: __("Leave of the person on it, or a holiday on its own list"),
			},
			milestone: {
				label: __("Milestone"),
				meaning: __("One date, as a deadline or a go-live"),
			},
			link: {
				label: __("Waits for"),
				meaning: __("A line runs to a row from the one it waits for"),
			},
		};
		const SWATCHES = {
			progress: "gantt-key-progress",
			off: "gantt-key-stripes",
			milestone: "gantt-key-milestone",
			link: "gantt-key-line",
		};
		const item = (state, with_meaning) => {
			const label = frappe.utils.escape_html(KEYS[state].label);
			const meaning = frappe.utils.escape_html(KEYS[state].meaning);
			const swatch =
				is_points && STATES[state]
					? `gantt-key-milestone state-${state}`
					: SWATCHES[state] || `gantt-key-dot state-${state}`;
			return `
			<span class="gantt-key-item" ${with_meaning ? "" : `title="${meaning}"`}>
				<span class="${swatch}"></span>
				${state === "stopped" ? `<s>${label}</s>` : `<span>${label}</span>`}
				${with_meaning && meaning ? `<span class="gantt-key-meaning">${meaning}</span>` : ""}
			</span>`;
		};
		const $button = frappe.ui.button({
			label: __("Color key"),
			title: __("Color key"),
			icon: "palette",
			variant: "ghost",
			css_class: "gantt-color-key-btn gantt-icon-label",
		});
		new frappe.ui.Popover({
			trigger: $button,
			side: "top",
			align: "end",
			css_class: "gantt-color-key-panel",
			content: () => $(`<div>${states.map((state) => item(state, true)).join("")}</div>`)[0],
		});
		this.$paging_area
			.find(".level-right")
			.append(
				`<div class="gantt-color-key">${states
					.map((state) => item(state))
					.join("")}</div>`,
				$button
			);
		this.fit_footer();
	}

	missing_text() {
		const { shown, total } = this.partly_loaded || {};
		if (!shown) return "";
		const numbers = [shown, total].map((number) => format_number(number, null, 0));
		if (total === null) return __("The first {0} in these dates", numbers);
		return this.group_field
			? __("{0} of {1} in open groups", numbers)
			: __("{0} of {1} in these dates", numbers);
	}

	row_button({ key, label, icon, onclick }) {
		return frappe.ui.button({
			label,
			icon,
			variant: "ghost",
			attrs: { "data-rows": key },
			onclick: () => void onclick(),
		});
	}

	/** The footer's controls that have no room. */
	row_menu() {
		const $button = frappe.ui.button({
			label: __("More"),
			title: __("More"),
			icon_right: "chevron-up",
			css_class: "gantt-row-menu",
			attrs: { "data-rows": "menu" },
		});
		const has_room = ({ key }) =>
			this.$row_buttons.find(`.gantt-row-list [data-rows="${key}"]`).is(":visible");
		new frappe.ui.Dropdown({
			trigger: $button,
			sheet_on_mobile: true,
			sheet_title: () => __("More"),
			options: () => {
				const options = this.row_choices(true)
					.filter((choice) => !has_room(choice))
					.map(({ label, icon, onclick }) => ({
						label,
						icon,
						// after the sheet, which keeps the focus until it closes
						onclick: () => void setTimeout(onclick),
					}));
				if (this.$paging_area.hasClass("fit-links")) {
					const shown = !!this.links_control.get_value();
					options.push({
						label: __("Dependencies"),
						icon: "workflow",
						selected: shown,
						onclick: () => this.links_control.set_value(shown ? 0 : 1),
					});
				}
				return options;
			},
		});
		return $button;
	}

	focus_row_button(key) {
		const $buttons = this.$row_buttons?.find("button[data-rows]:visible");
		const $button = $buttons?.filter(`[data-rows="${key}"], [data-rows="menu"]`);
		($button?.length ? $button : $buttons)?.first().trigger("focus");
	}

	plan_from_today({ name, title, end: previous_end }) {
		const { start, end } = this.calendar_settings.field_map;
		const now = moment(frappe.datetime.now_datetime());
		const from = this.datetime ? now.add(1, "hour").startOf("hour") : now.startOf("day");
		const to = from.clone().add(2, this.datetime ? "hours" : "days");
		const format = this.datetime ? frappe.defaultDatetimeFormat : frappe.defaultDateFormat;
		const values = { [start]: this.saved_date(start, from.format(format)) };
		const previous = { [start]: null };
		if (this.has_end_field) {
			values[end] = this.saved_date(end, to.format(format));
			previous[end] = previous_end;
		}
		// it leaves the list at once, so a second click can't save it again
		this.set_without_dates(this.without_dates.filter((row) => row.name !== name));
		return this.save_dates({ id: name, name: title }, values, previous).then((saved) => {
			if (saved) return true;
			// the next click checks it again
			this.locks.delete(String(name));
			return this.load_without_dates();
		});
	}

	setup_view_mode_buttons() {
		// view modes (for translation) __("Hour"), __("Day"), __("Week"), __("Month")
		if (this.$paging_area.find(".gantt-view-mode").length > 0) return;
		const set_zoom = (zoom) => {
			this.timeline.set_zoom(zoom);
			this.save_view_user_settings({ gantt_view_mode: zoom });
			$zoom_menu.find(".es-button__label").text(__(zoom));
			this.fit_footer();
		};
		const zoom_tabs = new frappe.ui.TabButtons({
			label: __("Gantt View Mode"),
			css_class: "gantt-view-mode me-2",
			options: this.zooms.map((zoom) => ({ label: __(zoom), value: zoom })),
			value: this.timeline.zoom,
			on_change: set_zoom,
		});
		const $zoom_menu = frappe.ui.button({
			label: __(this.timeline.zoom),
			icon_right: "chevron-down",
			css_class: "gantt-zoom-menu me-2",
		});
		new frappe.ui.Dropdown({
			trigger: $zoom_menu,
			sheet_on_mobile: true,
			sheet_title: () => __("Zoom"),
			options: () =>
				this.zooms.map((zoom) => ({
					label: __(zoom),
					selected: zoom === this.timeline.zoom,
					onclick: () => zoom_tabs.set_value(zoom),
				})),
		});
		const $today = frappe.ui.button({
			label: __("Today"),
			css_class: "gantt-today-btn",
			onclick: () => void this.go_to(frappe.datetime.now_datetime()),
		});
		this.$paging_area
			.find(".level-left")
			.append(
				zoom_tabs.$el,
				$zoom_menu,
				$today,
				this.go_to_button(),
				this.changes_button(),
				this.links_switch()
			);
		this.fit_footer();
	}

	/** Shows every dependency on the timeline, not only the selected row's. */
	links_switch() {
		if (!this.has_links || !this.shows_in_footer("links")) {
			this.links_control = null;
			return "";
		}
		const $wrapper = $('<div class="gantt-links-switch"></div>');
		const control = (this.links_control = frappe.ui.form.make_control({
			parent: $wrapper,
			df: {
				fieldtype: "Switch",
				fieldname: "show_links",
				label: __("Dependencies"),
				change: () => {
					const show = !!control.get_value();
					if (!this.timeline || show === this.timeline.show_links) return;
					this.timeline.set_show_links(show);
					this.update_color_key();
					this.save_view_user_settings({ gantt_show_links: show ? 1 : 0 });
				},
			},
			render_input: true,
		}));
		// the settings are as they were when the view opened; the timeline has the current state
		const show_links = this.timeline?.show_links ?? this.view_user_settings.gantt_show_links;
		control.set_value(show_links ? 1 : 0);
		$wrapper
			.find(".switch-control")
			.attr("title", __("Show a line for each row that waits for another"));
		return $wrapper;
	}

	set_colors() {
		const classes = new Set(this.tasks.map((task) => task.custom_class).filter(Boolean));
		const style = [...classes]
			.map((name) => `.gantt-timeline .${name} { --gantt-bar-color: #${name.slice(6)}; }`)
			.join("");
		this.$result.find("style.gantt-colors").remove();
		this.$result.prepend(`<style class="gantt-colors">${style}</style>`);
	}

	/** "What moved?": changes since a date, from the Version log; only when the DocType tracks changes. */
	changes_button() {
		if (!this.meta.track_changes || !this.dates_can_change) return "";
		const choices = [
			{ label: __("Off"), since: null },
			{
				label: __("Since Monday"),
				since: () => since(today().startOf("isoWeek")),
			},
			{
				label: __("Last 7 days"),
				since: () => since(today().subtract(7, "days")),
			},
			{
				label: __("Since the 1st"),
				since: () => since(today().startOf("month")),
			},
		];
		this.compare = { choice: choices[0], since: null, only_changed: false };
		const $button = frappe.ui.button({
			label: __("Changes"),
			title: __("Changes"),
			icon: "history",
			css_class: "gantt-changes-btn gantt-icon-label ms-2",
		});
		const set = (patch) => {
			Object.assign(this.compare, patch);
			if (!this.compare.since) this.compare.only_changed = false;
			const label = this.compare.since
				? __("Changes: {0}", [this.compare.choice.label])
				: __("Changes");
			$button.find(".es-button__label").text(label);
			$button.attr("title", label);
			$button.toggleClass("active", !!this.compare.since);
			this.fit_footer();
			if ("since" in patch) {
				this.changes = null;
				this.changes_for = null;
			}
			this.redraw();
		};
		new frappe.ui.Dropdown({
			trigger: $button,
			sheet_on_mobile: true,
			sheet_title: () => __("Show what moved"),
			options: () => [
				{
					group: __("Show what moved"),
					options: choices.map((choice) => ({
						label: choice.label,
						selected: choice === this.compare.choice,
						onclick: () => set({ choice, since: choice.since?.() || null }),
					})),
				},
				{
					group: __("Rows"),
					hide_label: true,
					options: [
						{
							label: __("Only rows that moved"),
							selected: this.compare.only_changed,
							disabled: !this.compare.since,
							onclick: () => set({ only_changed: !this.compare.only_changed }),
						},
					],
				},
			],
		});
		return $button;
	}

	/** What Changes shows, or else where the last move took it from. */
	change_of(item, task) {
		return this.logged_change_of(item, task) || this.moved_change_of(item, task);
	}

	moved_change_of(item, task) {
		const move = this.moved?.moves.find(({ name }) => name === item.name);
		if (!move || this.moved.undoing || !this.has_same_values(item, move.new)) return null;
		const was = this.move_dates(move.old);
		return was.start && { was, shift: this.days_moved(was, task) };
	}

	/** The dates of one of the documents in a move, as the Gantt shows them. */
	move_dates(values) {
		const { start, end } = this.calendar_settings.field_map;
		const from = this.shown_date(start, values[start]);
		return {
			start: from,
			end: (this.has_end_field && this.shown_date(end, values[end])) || from,
		};
	}

	days_moved(was, now) {
		const moved = (a, b) => (a && b ? moment(a).diff(moment(b), "days") : 0);
		return moved(now.end, was.end) || moved(now.start, was.start);
	}

	/** Dates this row had at `since`, who moved it last, and by how much; null when it didn't move. */
	logged_change_of(item, task) {
		const since = this.compare?.since;
		if (!since || !this.changes) return null;
		if (this.changes.added.includes(item.name)) return { added: true };
		const log = this.changes.changes[item.name];
		if (!log?.length) return null;
		const { start, end } = this.calendar_settings.field_map;
		const now = { start: task.start, end: task.no_end ? null : task.end };
		const was_at = (fieldname, value) => {
			const change = log.find((change) => change.field === fieldname);
			return change ? this.shown_date(fieldname, change.old) : value;
		};
		const was = { start: was_at(start, now.start) };
		was.end = this.has_end_field ? was_at(end, now.end) : was.start;
		// the log has no seconds when the user's time format shows none
		const same = (a, b) => same_date(a, b, "minute");
		// moved and put back is not a move
		if (same(was.start, now.start) && (!this.has_end_field || same(was.end, now.end)))
			return null;
		return { was, by: log.at(-1).by, shift: this.days_moved(was, now) };
	}

	/** Leave of its people, and its own days off when they differ from row to row, in its dates. */
	days_off_of(task, calendar = this.calendar) {
		const [from, to] = [task.start, task.end].map((date) => date?.slice(0, 10));
		const within = (ranges = []) =>
			from ? ranges.filter((range) => range.to >= from && range.from <= to) : [];
		return {
			busy: task.assigned.flatMap((user) =>
				within(calendar?.busy?.[user]).map((range) => ({ ...range, user }))
			),
			off: within(calendar?.off?.[String(task.id)]),
		};
	}

	/** After the rows: the date changes and the calendar for them, once per new set of rows. */
	load_extras() {
		if (this.compare?.since) this.load_changes();
		this.load_screen_calendar();
		this.load_hidden_tasks();
	}

	/** Rows that are left out but can clash with loaded ones, for the marks on the bars. */
	load_hidden_tasks() {
		const key = JSON.stringify([this.answer_id, this.window, this.tasks.length]);
		if (key === this.hidden_tasks_for) return;
		this.hidden_tasks_for = key;
		this.fetch_hidden_tasks(this.tasks, this.window).then(
			(tasks) => {
				if (key !== this.hidden_tasks_for) return;
				const had_some = this.hidden_tasks?.length;
				this.hidden_tasks = tasks;
				if (had_some || tasks.length) this.redraw();
			},
			() => {}
		);
	}

	/** The rows that `tasks` leaves out: a filter those that hold the same `resource` in these
	 * dates, a filter or the dates those in an order with one of `tasks`. */
	async fetch_hidden_tasks(tasks, range) {
		const { resource, gantt_waits_for } = this.calendar_settings;
		const is_filtered = this.get_filters_for_args().length;
		const fetch = (fieldname, dates) => {
			if (!fieldname || !this.is_field(fieldname)) return [];
			const values = new Set(tasks.map((task) => task.values[fieldname]).filter(Boolean));
			if (!values.size) return [];
			const args = super.get_args();
			args.filters = [[this.doctype, fieldname, "in", [...values]]];
			Object.assign(this.with_dates(args, dates), { start: 0, page_length: BATCH });
			return this.fetch_rows(args);
		};
		const rows = await Promise.all([
			is_filtered ? fetch(resource, range) : [],
			is_filtered || !this.whole ? fetch(gantt_waits_for?.same, null) : [],
		]);
		const loaded = new Set(tasks.map(({ id }) => String(id)));
		const hidden = rows
			.flat()
			.uniqBy((row) => row.name)
			.filter((row) => !loaded.has(String(row.name)))
			.map((row) => this.make_task(row));
		this.add_ids_to_names([...tasks, ...hidden]);
		return hidden;
	}

	load_changes() {
		const { since } = this.compare;
		// a row that was saved again can have moved
		const key = JSON.stringify([since, this.data.map((item) => [item.name, item.modified])]);
		if (key === this.changes_for) return;
		this.changes_for = key;
		const names = this.data.map((item) => item.name);
		this.fetch_date_changes(names, { since }).then(
			(changes) => {
				if (key !== this.changes_for) return;
				this.changes = changes;
				this.redraw();
			},
			() => {
				if (key === this.changes_for) this.changes_failed = true;
			}
		);
	}

	/** `get_date_changes` of the server for all of these documents. */
	fetch_date_changes(names, opts) {
		const parts = [];
		for (let i = 0; i < names.length; i += CHANGES_NAMES) {
			parts.push(names.slice(i, i + CHANGES_NAMES));
		}
		const requests = parts.map((names) =>
			this.request("frappe.desk.gantt.get_date_changes", {
				doctype: this.doctype,
				names,
				fields: this.date_fields,
				...opts,
			})
		);
		return Promise.all(requests).then((replies) => {
			replies.forEach((reply) => frappe.update_user_info(reply.user_info));
			return {
				changes: Object.assign({}, ...replies.map((reply) => reply.changes)),
				added: replies.flatMap((reply) => reply.added),
			};
		});
	}

	/** Date changes and calendar parts that failed load again with the rows, not with each redraw. */
	retry_failed_extras() {
		if (this.changes_failed) this.changes_for = null;
		this.changes_failed = false;
		this.calendar_dates = (this.calendar_dates || []).filter((part) => !part.failed);
	}

	/** Loads the calendar for the dates on screen, with a screen more on each side. */
	load_screen_calendar() {
		const { from, to } = this.screen;
		this.reset_calendar();
		if (!this.missing_calendar(from, to).length) return;
		const days = frappe.datetime.get_day_diff(to, from);
		this.load_calendar(
			frappe.datetime.add_days(from, -days),
			frappe.datetime.add_days(to, days)
		);
	}

	/** Other people or filters have another calendar; the old one shows until the new one loads. */
	reset_calendar() {
		const users = [...new Set(this.tasks.flatMap((task) => task.assigned))].sort();
		const filters = this.get_filters_for_args();
		// for days off that differ from row to row, when an app sends them
		const names =
			this.calendar_has_off === false
				? []
				: this.tasks.map((task) => String(task.id)).sort();
		const key = JSON.stringify([users, filters, names]);
		if (key === this.calendar_key) return;
		this.calendar_key = key;
		this.calendar_args = { users, filters, names };
		this.calendar_dates = [];
		this.next_calendar = new_calendar();
	}

	/** The parts of these dates the calendar was not loaded for yet. */
	missing_calendar(from, to) {
		const missing = [];
		// no app has one
		if (frappe.views.GanttView.no_calendar) return missing;
		let at = from;
		for (const range of this.calendar_dates) {
			if (range.to < at || range.from > to) continue;
			if (range.from > at) missing.push([at, frappe.datetime.add_days(range.from, -1)]);
			at = frappe.datetime.add_days(range.to, 1);
		}
		if (at <= to) missing.push([at, to]);
		return missing;
	}

	/** At most CALENDAR_DAYS from `around`; a promise while something is loading, else null. */
	load_calendar(from, to, around = this.screen) {
		const { add_days } = frappe.datetime;
		const nearest = add_days(around.from, -CALENDAR_DAYS);
		const furthest = add_days(around.to, CALENDAR_DAYS);
		const first = from < nearest ? nearest : from;
		const last = to > furthest ? furthest : to;
		this.reset_calendar();
		const parts = this.missing_calendar(first, last).flatMap(([from, to]) =>
			this.calendar_parts(from, to)
		);
		if (parts.length) {
			this.calendar_dates = [...this.calendar_dates, ...parts].sort((a, b) =>
				a.from < b.from ? -1 : 1
			);
			const loading = Promise.all([this.calendar_loading, this.fetch_calendar(parts)]).then(
				() => {
					if (this.calendar_loading === loading) this.calendar_loading = null;
				}
			);
			this.calendar_loading = loading;
		}
		return this.calendar_loading;
	}

	/** These dates in parts that one request can ask for. */
	calendar_parts(from, to) {
		const { add_days } = frappe.datetime;
		const parts = [];
		for (let at = from; at <= to; at = add_days(at, CALENDAR_DAYS)) {
			const end = add_days(at, CALENDAR_DAYS - 1);
			parts.push({ from: at, to: end < to ? end : to });
		}
		return parts;
	}

	request_calendar({ from, to }, args) {
		const { doctype } = this;
		const dates = { from_date: from, to_date: to };
		return this.request("frappe.desk.gantt.get_calendar", { doctype, ...dates, ...args });
	}

	add_to_calendar(calendar, part) {
		Object.assign(calendar.holidays, part.holidays);
		calendar.covered.push(...part.covered);
		// leave over the edge of two parts is in both
		const add = (all, added) => {
			for (const [key, ranges] of Object.entries(added || {})) {
				all[key] = (all[key] || [])
					.concat(ranges)
					.uniqBy((range) => `${range.from} ${range.to} ${range.label}`);
			}
		};
		add(calendar.busy, part.busy);
		add(calendar.off, part.off);
	}

	/** Sets the days off of rows that the Gantt on screen may not have, as those to print. */
	async load_days_off(tasks, { from, to }) {
		if (GanttView.no_calendar || !tasks.length) return;
		const calendar = new_calendar();
		const args = {
			users: [...new Set(tasks.flatMap((task) => task.assigned))],
			filters: this.get_filters_for_args(),
			names: this.calendar_has_off === false ? [] : tasks.map((task) => String(task.id)),
		};
		const parts = this.calendar_parts(from, to);
		const replies = await Promise.all(parts.map((part) => this.request_calendar(part, args)));
		replies.filter(Boolean).forEach((reply) => this.add_to_calendar(calendar, reply));
		tasks.forEach((task) => Object.assign(task, this.days_off_of(task, calendar)));
	}

	fetch_calendar(parts) {
		const calendar = this.next_calendar;
		const has_days = (part) =>
			part?.covered.length ||
			!$.isEmptyObject(part?.holidays) ||
			!$.isEmptyObject(part?.busy) ||
			!$.isEmptyObject(part?.off);
		// the calendar it replaces goes away
		let changed = this.calendar !== calendar && has_days(this.calendar);
		let has_off = false;
		const add = (part) => {
			if (!part) {
				frappe.views.GanttView.no_calendar = true;
				return;
			}
			if (has_days(part)) changed = true;
			frappe.update_user_info(part.user_info);
			this.add_to_calendar(calendar, part);
			if (part.off) has_off = true;
		};
		const requests = parts.map((part) =>
			this.request_calendar(part, this.calendar_args)
				// weekends are off on these days; the request already showed its error
				.then(add, () => (part.failed = true))
		);
		return Promise.all(requests).then(() => {
			if (calendar !== this.next_calendar) return;
			// an app leaves `off` out when this DocType's rows never have their own
			if (parts.some((part) => !part.failed)) this.calendar_has_off ??= has_off;
			this.calendar = calendar;
			if (changed) this.redraw();
		});
	}

	get_item(name) {
		return this.data.find((item) => item.name === name);
	}
};
