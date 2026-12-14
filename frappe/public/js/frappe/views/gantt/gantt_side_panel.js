import { wall_time } from "./gantt_timeline.js";

frappe.provide("frappe.views");

// how many saves of a document its date changes go back
const HISTORY_LIMIT = 20;

/** One document's dates and progress as a draft saved only with Save, plus the DocType's popup. */
frappe.views.GanttSidePanel = class GanttSidePanel {
	constructor(opts) {
		this.view = opts.view;
		this.el = document.createElement("aside");
		this.el.className = "gantt-side-panel";
		this.el.hidden = true;
		this.el.setAttribute("aria-label", __("Details"));
		this.el.tabIndex = -1;
		opts.parent.appendChild(this.el);
		// before the picker hides itself on Escape
		this.el.addEventListener(
			"keydown",
			() => (this.picker_open = this.has_open_picker()),
			true
		);
		this.el.addEventListener("keydown", (e) => {
			if (e.key === "Escape" && this.picker_open) {
				// Escape also takes the focus off the field, in a later handler
				setTimeout(() => this.open && this.el.focus({ preventScroll: true }));
			} else if (e.key === "Escape") {
				this.request_close();
			}
			if (e.key === "Tab" && frappe.is_mobile()) this.keep_focus_inside(e);
		});
		// a field that was in use gets the values that came in meanwhile
		this.el.addEventListener("focusout", () => setTimeout(() => this.update_controls()));
		// before the router, which would show the page again
		addEventListener("popstate", this.on_back, true);
	}

	/** On a phone the panel fills the screen, so Back closes it before it leaves the page. */
	add_back_entry() {
		if (this.back_entry) return;
		this.back_entry = true;
		history.pushState({ ...history.state, gantt_panel: true }, "", location.href);
	}

	on_back = (e) => {
		if (this.leaving_back_entry) {
			this.leaving_back_entry = false;
			e.stopImmediatePropagation();
			return;
		}
		// Back from a form opened from the panel comes back to the panel
		if (!this.back_entry || !this.view.$page.is(":visible")) return;
		e.stopImmediatePropagation();
		// back again for "Keep editing"; closing takes it away
		this.back_entry = false;
		this.add_back_entry();
		this.request_close();
	};

	/** Closed another way: its Back entry goes too. */
	drop_back_entry() {
		if (!this.back_entry) return;
		this.back_entry = false;
		// another page was opened on top of it: Back would leave the Gantt
		if (!history.state?.gantt_panel) return;
		this.leaving_back_entry = true;
		history.back();
	}

	get open() {
		return !this.el.hidden;
	}

	get field_map() {
		return this.view.calendar_settings.field_map;
	}

	has_open_picker() {
		return Object.values(this.controls || {}).some((control) => control.datepicker?.visible);
	}

	/** The panel covers a phone's screen, so Tab goes round inside it. */
	keep_focus_inside(e) {
		const parts = [
			...this.el.querySelectorAll("button:enabled, input:enabled, select:enabled, a[href]"),
		].filter((el) => el.offsetParent);
		const edge = e.shiftKey ? parts[0] : parts.at(-1);
		if (document.activeElement !== edge && document.activeElement !== this.el) return;
		e.preventDefault();
		(e.shiftKey ? parts.at(-1) : parts[0])?.focus();
	}

	/** Between a phone and a wide screen the panel floats over the dates, or is below them. */
	is_between(orientation) {
		const sizes = "(min-width: 768px) and (max-width: 1279.98px)";
		return matchMedia(`${sizes} and (orientation: ${orientation})`).matches;
	}

	/** How much of the timeline the panel floats over: a laptop's screen has no room beside it. */
	covered_width() {
		return this.is_between("landscape") ? this.el.offsetWidth : 0;
	}

	open_panel({ keyboard } = {}) {
		if (frappe.is_mobile()) this.add_back_entry();
		if (!this.open) {
			this.el.hidden = false;
			// the edges at the right move clear of it
			this.view.timeline?.update_size();
			// a double click's second click goes through to the layout, which opens the form
			this.just_opened = true;
			this.el.classList.add("just-opened");
			setTimeout(() => {
				this.just_opened = false;
				this.el.classList.remove("just-opened");
			}, 400);
		}
		if (frappe.is_mobile()) {
			this.el.setAttribute("role", "dialog");
			this.el.setAttribute("aria-modal", "true");
		}
		if (keyboard || frappe.is_mobile()) this.el.focus({ preventScroll: true });
	}

	/** Asks first when the open one has unsaved changes; `on_show` runs once it shows. */
	show(task, opts) {
		if (this.task && task && String(this.task.id) === String(task.id) && this.open) {
			return opts?.on_show?.();
		}
		this.confirm_discard(() => {
			this.task = task;
			this.mode = "doc";
			this.rows_id = (this.rows_id || 0) + 1;
			this.missing = false;
			this.last_item = this.view.get_item(task.id);
			this.linked = new Map();
			this.linked_key = null;
			this.locks_key = null;
			this.reset_draft();
			this.render();
			this.open_panel(opts);
			this.view.timeline?.set_selected(task.id);
			if (this.is_between("portrait")) this.view.timeline?.show_row(task.id);
			opts?.on_show?.();
		});
	}

	show_without_dates(rows) {
		this.show_list("without_dates", rows);
	}

	show_moved() {
		this.show_list("moved", this.view.moved.dated, this.view.moved_title());
	}

	refresh_moved() {
		if (!this.open || this.mode !== "moved") return;
		const { moved } = this.view;
		if (!moved) return this.close();
		this.rows = moved.dated;
		this.title = this.view.moved_title();
		const had_focus = this.el.contains(document.activeElement);
		this.render();
		if (had_focus) this.el.focus({ preventScroll: true });
	}

	/** The late rows before the loaded dates; `title` has how many there are. */
	show_outside(side, title) {
		this.show_list(side, null, title, () => {
			const { rows_id, view } = this;
			view.fetch_outside().then(
				(rows) => rows_id === this.rows_id && this.show_list(side, rows, title),
				// the request has shown its error
				() => rows_id === this.rows_id && this.close()
			);
		});
	}

	/** Shows a list of rows; null while they load. */
	show_list(mode, rows, title, then) {
		this.confirm_discard(() => {
			// for Escape: its button is not in the timeline; a refresh takes no focus from elsewhere
			const keyboard = this.mode !== mode || this.el.contains(document.activeElement);
			this.task = null;
			this.mode = mode;
			this.rows = rows;
			this.rows_id = (this.rows_id || 0) + 1;
			this.title = title;
			this.render();
			this.open_panel({ keyboard });
			this.view.timeline?.set_selected(null);
			then?.();
		});
	}

	/** For a list of other rows: these are from before. */
	close_outside() {
		if (this.open && this.mode === "earlier") this.close();
	}

	request_close() {
		this.confirm_discard(() => this.close());
	}

	close() {
		const { task, mode } = this;
		const had_focus = this.el.contains(document.activeElement);
		this.el.hidden = true;
		this.view.timeline?.update_size();
		this.drop_back_entry();
		this.view.timeline?.set_preview(null);
		this.remove_controls();
		this.task = null;
		this.mode = null;
		this.rows_id = (this.rows_id || 0) + 1;
		this.draft = null;
		this.loaded = null;
		this.warn_on_leave(false);
		this.view.timeline?.set_selected(null);
		// after the desk's own Escape, which takes the focus off everything
		if (!had_focus) return;
		setTimeout(() => {
			if (task) this.view.timeline.focus_task(task.id);
			else if (mode) this.view.focus_row_button(mode);
		});
	}

	/** As form.js does. */
	warn_on_leave(on) {
		on &&= !frappe.boot.developer_mode;
		if (on === Boolean(this.on_leave)) return;
		if (on) {
			this.on_leave = (event) => {
				if (frappe.urllib.is_downloading) return;
				event.preventDefault();
				event.returnValue = "";
			};
			addEventListener("beforeunload", this.on_leave, { capture: true });
		} else {
			removeEventListener("beforeunload", this.on_leave, { capture: true });
			this.on_leave = null;
		}
	}

	/** Each date picker listens on the window until it is destroyed. */
	remove_controls() {
		for (const control of Object.values(this.controls || {})) control.datepicker?.destroy();
		this.controls = {};
	}

	confirm_discard(proceed) {
		if (!this.is_dirty() || (this.is_saving() && !this.edited_since_save())) return proceed();
		const dialog = frappe.confirm(
			__("Your changes in the side panel are not saved yet. Discard them?"),
			() => {
				this.draft = null;
				this.warn_on_leave(false);
				this.view.timeline?.set_preview(null);
				proceed();
			},
			null,
			__("Discard"),
			__("Keep editing")
		);
		dialog.on("hidden", () =>
			// after the desk's own Escape
			setTimeout(() => {
				if (this.is_dirty() && document.activeElement === document.body)
					this.el.focus({ preventScroll: true });
			})
		);
	}

	/** The row's values; the last ones seen when it left the list while it was being edited. */
	item() {
		return this.task && (this.view.get_item(this.task.id) || this.last_item);
	}

	saved_values() {
		const item = this.item() || {};
		const { start, end } = this.field_map;
		const values = { [start]: item[start] || null };
		if (this.view.has_end_field) values[end] = item[end] || null;
		if (this.view.progress_field)
			values[this.view.progress_field] = item[this.view.progress_field] || 0;
		return values;
	}

	reset_draft() {
		this.loaded = this.saved_values();
		this.draft = { ...this.loaded };
		this.before_edit = {};
	}

	/** The values of a drag take the place of those typed for the same document. */
	take_values(task, values) {
		if (this.task && String(this.task.id) === String(task.id) && this.is_dirty())
			Object.assign(this.draft, values);
	}

	/** Takes the saved values for the fields not edited here, and remembers what the others were. */
	update_draft() {
		// a field can be locked after it was edited
		const edited = this.edited_fields().filter((name) => this.can_change(name));
		for (const [fieldname, value] of Object.entries(this.saved_values())) {
			if (edited.includes(fieldname)) {
				this.before_edit[fieldname] ??= { value: this.loaded[fieldname] };
			} else {
				delete this.before_edit[fieldname];
				this.draft[fieldname] = value;
			}
			this.loaded[fieldname] = value;
		}
	}

	/** Fields edited here whose saved value is not the one the edit started from. */
	conflicts() {
		return this.edited_fields().filter((fieldname) => {
			const before = this.before_edit[fieldname];
			return before && this.differs(fieldname, before.value, this.loaded[fieldname]);
		});
	}

	differs(fieldname, a, b) {
		if (a === b) return false;
		if (fieldname === this.view.progress_field) return Number(a || 0) !== Number(b || 0);
		if (!a || !b) return !a !== !b;
		return !wall_time(a).isSame(wall_time(b));
	}

	edited_fields() {
		if (!this.draft) return [];
		return Object.keys(this.draft).filter((fieldname) =>
			this.differs(fieldname, this.draft[fieldname], this.loaded[fieldname])
		);
	}

	is_dirty() {
		return this.edited_fields().length > 0;
	}

	/** Whether a field was edited after Save was clicked. */
	edited_since_save() {
		const sent = this.sent || {};
		return this.edited_fields().some(
			(fieldname) =>
				!(fieldname in sent) ||
				this.differs(fieldname, this.draft[fieldname], sent[fieldname])
		);
	}

	/** This draft is being saved: the rows show its values before the server has them. */
	is_saving() {
		return Boolean(this.draft) && this.saving === this.draft;
	}

	refresh() {
		// these rows stay as they were when the list opened; see refresh_moved
		if (!this.open || ["earlier", "moved"].includes(this.mode)) return;
		if (this.mode === "doc") {
			const task = this.view.tasks.find((t) => String(t.id) === String(this.task.id));
			if (!task && !this.is_dirty()) return this.close();
			this.missing = !task;
			if (task) {
				this.task = task;
				this.last_item = this.view.get_item(task.id);
			}
			if (!this.is_saving()) this.update_draft();
		}
		// the fields stay, so typing goes on while new values come in
		const had_focus = this.el.contains(document.activeElement);
		if (this.built_for && this.built_for === this.build_key()) this.update();
		else this.render();
		if (had_focus && document.activeElement === document.body)
			this.el.focus({ preventScroll: true });
		if (this.mode === "doc") this.view.timeline?.set_selected(this.task.id);
	}

	build_key() {
		return this.mode === "doc" && JSON.stringify([this.task.id, this.editable_fields()]);
	}

	editable_fields() {
		const item = this.item();
		return Object.keys(this.draft).filter((name) => this.view.can_edit(item, name));
	}

	/** Dates change together. */
	can_change(fieldname) {
		return this.view.date_fields.includes(fieldname)
			? this.task.editable
			: this.view.can_edit(this.item(), fieldname);
	}

	render() {
		this.remove_controls();
		// a tooltip is not in the panel, so it would stay when its button goes
		$(this.el)
			.find(".es-button")
			.each((_, button) => $(button).data("es-tooltip")?.destroy());
		this.el.replaceChildren();
		this.built_for = this.build_key();
		if (this.mode === "without_dates") return this.render_without_dates();
		if (this.mode === "moved") return this.render_moved();
		if (this.mode !== "doc") return this.render_outside();
		const { task } = this;
		const editable = this.editable_fields();
		// the dates change together
		const dates = task.editable ? this.view.date_fields : [];

		const head = this.make("div", "gantt-panel-head");
		head.append(
			this.make("span", "gantt-panel-id ellipsis", task.id),
			this.button({
				icon: "maximize-2",
				tooltip: __("Open full form"),
				onclick: () => frappe.set_route("Form", this.view.doctype, task.id),
			}),
			this.button({ icon: "x", tooltip: __("Close"), onclick: () => this.request_close() })
		);

		const body = this.make("div", "gantt-panel-body");
		this.info_el = this.make("div", "gantt-panel-info");
		const fields = this.make("div", "gantt-panel-fields");
		for (const fieldname of this.view.date_fields) {
			this.add_control(fields, fieldname, !dates.includes(fieldname));
		}
		this.duration_el = this.make("p", "gantt-panel-duration");
		fields.append(this.duration_el);
		const progress = this.view.progress_field;
		if (progress) this.add_control(fields, progress, !editable.includes(progress));

		this.details_el = this.make("dl", "gantt-panel-details");
		this.links_el = this.make("div", "gantt-panel-links");
		this.history_el = this.make("div", "gantt-panel-history");
		this.extra_el = this.make("div", "gantt-panel-extra");
		body.append(
			this.info_el,
			fields,
			this.details_el,
			this.links_el,
			this.history_el,
			this.extra_el
		);

		this.el.append(head, body);
		if (dates.length || editable.includes(progress)) this.el.append(this.footer());
		this.update();
	}

	update() {
		this.update_details();
		this.update_controls();
		this.load_history();
		this.load_linked();
		this.load_locks();
		const custom = this.view.settings.gantt_custom_popup_html;
		if (custom && typeof custom === "function") {
			const html = custom(this.task, this.item());
			if (html !== this.extra_el.shown) this.extra_el.innerHTML = html;
			this.extra_el.shown = html;
		}
		this.update_state();
	}

	/** Keeps what is shown when it is the same: focus stays, and it is not read out again. */
	fill(el, parts) {
		const html = parts.map((part) => part.outerHTML).join("");
		if (html !== el.shown) el.replaceChildren(...parts);
		el.shown = html;
	}

	update_info() {
		const edited = this.edited_dates();
		// the colour and the notes go with the dates typed
		const task = edited.length ? this.view.task_at(...edited) : this.task;
		const item = edited.length ? task.values : this.item();
		const info = [this.make("h3", "gantt-panel-title", task.name)];
		const [status, theme] = frappe.get_indicator(item, this.view.doctype) || [];
		if (status) {
			const line = this.make("div", "gantt-panel-status");
			line.append($(frappe.ui.badge.html({ label: status, theme }))[0]);
			// up here: an open date picker covers what is under the dates
			const notes = this.move_notes().filter(
				([kind]) => kind !== "late" || !this.view.has_links
			);
			const reasons = [
				...(this.view.timeline?.late_of(task) || []),
				...(task.stopped && task.stopped !== status ? [["", task.stopped]] : []),
				...task.notes,
				...notes.map(([kind, text]) => [kind === "moved" ? "warning" : kind, text]),
			];
			line.append(
				...reasons.map(([kind, text]) => this.make("span", `gantt-note ${kind}`, text))
			);
			info.push(line);
		}
		if (!task.editable) {
			info.push(frappe.ui.alert({ title: this.lock_text(item), icon: "lock" })[0]);
		}
		info.push(...(task.busy || []).map((range) => this.leave_note(range)));
		if (task.bad_dates || task.no_end) {
			info.push(
				this.warning_note(
					task.bad_dates
						? this.view.datetime
							? __(
									"The end is before the start, so it shows at its start until you fix the dates."
							  )
							: __(
									"The end is before the start, so it shows as one day until you fix the dates."
							  )
						: this.view.datetime
						? __("There is no end date, so it shows at its start.")
						: __("There is no end date, so it shows as one day.")
				)
			);
		}
		if (this.missing) {
			info.push(
				this.warning_note(__("This is no longer in the list. Your changes are not saved."))
			);
		}
		info.push(...this.conflicts().map((fieldname) => this.conflict_note(fieldname)));
		this.fill(this.info_el, info);
	}

	/** The fields the list shows, and who it is assigned to. */
	update_details() {
		const item = this.item();
		const unset = (df) =>
			item[df.fieldname] == null ||
			item[df.fieldname] === "" ||
			(df.fieldtype === "Rating" && !item[df.fieldname]);
		const { about } = this.task;
		const reference = this.view.calendar_settings.gantt_reference;
		const rows = this.view
			.detail_fields()
			.filter((df) => !unset(df) && !(about && df.fieldname === reference?.doctype))
			.map((df) => [
				__(df.label, null, this.view.doctype),
				frappe.format(item[df.fieldname], df, null, item),
			]);
		if (about) {
			const title = frappe.utils.escape_html(about.title);
			const link = frappe.utils.get_form_link(about.doctype, about.name, true, title);
			rows.unshift([__(about.doctype), link]);
		}
		const people = this.task.assigned.map((user) => frappe.user.full_name(user)).join(", ");
		if (people) {
			rows.unshift([this.view.assigned_label, frappe.utils.escape_html(people)]);
		}
		const parts = rows
			.filter(([, value]) => value && value.trim())
			.flatMap(([label, value]) => {
				const dd = this.make("dd", "ellipsis");
				dd.innerHTML = value;
				return [this.make("dt", "", label), dd];
			});
		this.fill(this.details_el, parts);
	}

	/** Shows the draft's values, except in a field that is in use. */
	update_controls() {
		if (!this.draft) return;
		for (const [fieldname, control] of Object.entries(this.controls)) {
			const in_use =
				control.wrapper.contains(document.activeElement) || control.datepicker?.visible;
			if (in_use || control.setting) continue;
			if (this.differs(fieldname, this.control_value(control), this.draft[fieldname]))
				this.set_control(control, this.draft[fieldname]);
		}
	}

	/** The value it was set to while it shows that, also when it shows it rounded. */
	control_value(control) {
		const value = control.get_value();
		return value === control.shown ? control.source : value;
	}

	/** Sets a control, which can round its value: that alone is not an edit. */
	set_control(control, value) {
		control.source = value;
		if (control.slider) control.slider.value = Number(value) || 0;
		control.setting = (control.setting || 0) + 1;
		return Promise.resolve(control.set_value(value)).finally(() => {
			control.setting--;
			if (!control.setting) control.shown = control.get_value();
		});
	}

	warning_note(text) {
		return frappe.ui.alert({ title: text, theme: "yellow" })[0];
	}

	conflict_note(fieldname) {
		const docfield = frappe.meta.get_docfield(this.view.doctype, fieldname);
		const label = __(docfield.label, null, this.view.doctype);
		const value = this.loaded[fieldname];
		if (fieldname !== this.view.progress_field && !value) {
			return this.warning_note(
				__("{0} was cleared while you were editing. Save replaces it with your value.", [
					label,
				])
			);
		}
		return this.warning_note(
			__(
				"{0} was changed to {1} while you were editing. Save replaces it with your value.",
				[
					label,
					fieldname === this.view.progress_field
						? value
						: this.view.timeline.format(this.view.shown_date(fieldname, value)),
				]
			)
		);
	}

	lock_text(item) {
		const { date_fields, locks, doctype } = this.view;
		const { fieldnames = [] } = locks.get(String(item.name)) || {};
		const locked = fieldnames.find((name) => date_fields.includes(name));
		const once = date_fields
			.map((name) => frappe.meta.get_docfield(doctype, name))
			.find((df) => df?.set_only_once);
		let title = __("You can't change these dates.");
		const stopped_with = this.view.stopped_with(item);
		if (item.docstatus === 2) {
			title = __("Cancelled. The dates can't change.");
		} else if (stopped_with) {
			title = __("{0}, so the dates can't change.", [stopped_with]);
		} else if (this.view.locked_reason) {
			title = this.view.locked_reason;
		} else if (locked) {
			const { label } = frappe.meta.get_docfield(doctype, locked);
			title = __("The form locks {0}, so the dates can't change here.", [
				__(label, null, doctype),
			]);
		} else if (item.docstatus === 1) {
			title = __("Submitted. The dates can't change after submit.");
		} else if (once) {
			title = __("{0} is set only once, so the dates can't change here.", [
				__(once.label, null, doctype),
			]);
		}
		return title;
	}

	add_control(parent, fieldname, read_only) {
		const docfield = frappe.meta.get_docfield(this.view.doctype, fieldname);
		const { precision, non_negative } = docfield;
		// a masked date is not one
		const fieldtype = this.view.is_masked(fieldname) ? "Data" : docfield.fieldtype;
		const wrapper = this.make("div", "gantt-panel-field");
		if (fieldtype === "Datetime") wrapper.classList.add("wide");
		parent.append(wrapper);
		const control = frappe.ui.form.make_control({
			df: {
				fieldname,
				fieldtype,
				precision,
				non_negative,
				label: __(docfield.label, null, this.view.doctype),
				read_only: read_only ? 1 : 0,
				// the whole Gantt is in one time zone
				hide_timezone: 1,
				onchange: () => {
					if (control.setting || !this.draft) return;
					const was = this.draft_date(fieldname);
					this.draft[fieldname] = this.control_value(control);
					if (control.slider) control.slider.value = Number(this.draft[fieldname]) || 0;
					if (fieldname === this.field_map.start) this.move_end(was);
					this.update_state();
					if (this.view.date_fields.includes(fieldname)) this.show_dates();
				},
			},
			parent: wrapper,
			// without one, a Datetime takes going back to its last value as no change
			doc: {},
			render_input: true,
		});
		this.controls[fieldname] = control;
		if (fieldname === this.view.progress_field && !read_only)
			this.add_slider(wrapper, control);
		// before the field is left: Tab skips a button that is disabled
		control.$input?.on("input", () => {
			for (const button of [this.cancel_button, this.save_button])
				if (button && !this.is_saving()) button.disabled = false;
		});
		if (["Date", "Datetime"].includes(fieldtype) && !read_only) {
			control.$input[0].addEventListener("change", () => this.read_typed(control), true);
			// the control sets today at once on a "t", also the one in "15 Oct" or "tomorrow"
			const keep_t = (e) => e.key?.toLowerCase() === "t" && e.stopPropagation();
			wrapper.addEventListener("keydown", keep_t, true);
		}
		this.set_control(control, this.draft[fieldname]);
	}

	/** Before the control reads a typed date: it takes "15 Jan" for another day, and a day
	 * without a time for midnight. */
	read_typed(control) {
		const { fieldname, fieldtype } = control.df;
		const text = control.$input.val().trim();
		const counts_from_today = /^t(oday)?(?=\s*[+-])/i;
		if (counts_from_today.test(text)) {
			const { get_today, now_datetime } = frappe.datetime;
			const today = fieldtype === "Datetime" ? now_datetime() : get_today();
			control.$input.val(text.replace(counts_from_today, control.format_for_input(today)));
			return;
		}
		// the control itself counts from a date, as in "+2d"
		if (!text || /[+-]\s*\d*\.?\d+\s*[a-z]\s*$/i.test(text)) return;
		const date = frappe.views.read_gantt_date(text);
		if (!date) {
			control.$input.val(control.format_for_input(this.draft[fieldname]));
			frappe.views.show_not_a_date(text);
			// typing enabled its buttons
			setTimeout(() => this.task && this.update_state());
			return;
		}
		let typed = moment(date.day).format(frappe.datetime.get_user_date_fmt().toUpperCase());
		if (fieldtype === "Datetime") {
			const time = date.time || this.draft_date(fieldname)?.slice(11) || "00:00:00";
			typed += ` ${frappe.datetime.str_to_user(time, true)}`;
		}
		if (typed !== text) control.$input.val(typed);
	}

	/** Progress can be dragged as well as typed. */
	add_slider(wrapper, control) {
		const { fieldname, label } = control.df;
		const slider = this.make("input", "gantt-panel-slider");
		Object.assign(slider, { type: "range", min: 0, max: 100, step: 5 });
		slider.setAttribute("aria-label", label);
		slider.addEventListener("input", () => {
			this.draft[fieldname] = Number(slider.value);
			this.set_control(control, this.draft[fieldname]);
			this.update_state();
		});
		wrapper.classList.add("has-slider");
		control.$wrapper.find(".control-input-wrapper").prepend(slider);
		control.slider = slider;
	}

	footer() {
		const footer = this.make("div", "gantt-panel-footer");
		this.unsaved_el = this.make("span", "gantt-panel-unsaved", __("Not saved"));
		this.cancel_button = this.button({ label: __("Cancel"), onclick: () => this.cancel() });
		this.save_button = this.button({
			label: __("Save"),
			variant: "solid",
			onclick: () => this.save(),
		});
		footer.append(this.unsaved_el, this.cancel_button, this.save_button);
		return footer;
	}

	update_state() {
		const dirty = this.is_dirty();
		const [, from, to] = this.edited_dates();
		const can_cancel = dirty && !this.is_saving();
		const can_save = can_cancel && !(to < from);
		const { activeElement } = document;
		const loses_focus =
			(!can_save && activeElement === this.save_button) ||
			(!can_cancel && activeElement === this.cancel_button);
		if (this.unsaved_el) this.unsaved_el.hidden = !dirty;
		this.warn_on_leave(dirty);
		if (this.save_button) this.save_button.disabled = !can_save;
		if (this.cancel_button) this.cancel_button.disabled = !can_cancel;
		if (loses_focus) this.el.focus({ preventScroll: true });
		const edited = this.edited_dates();
		if (this.task) this.view.timeline?.set_preview(...edited);
		this.update_info();
		this.load_around();
		if (this.duration_el) this.duration_el.textContent = this.duration_text();
		if (this.links_el) this.render_links();
	}

	/** The leave and the clashing rows at the dates shown, which may not be loaded. */
	load_around() {
		const { task } = this;
		if (!task?.start || task.stopped) return;
		const [, from = task.start, to = task.end] = this.edited_dates();
		if (to < from) return;
		const update = () => this.task === task && this.update();
		this.view.load_others(task, from, to)?.then(update);
		// a row it pushes can land on a leave too
		const ends = [...this.view.timeline.preview_of(task, from, to).values()];
		const last = ends
			.map(({ end }) => (end || to).slice(0, 10))
			.sort()
			.at(-1);
		if (!this.view.missing_calendar(from.slice(0, 10), last).length) return;
		this.view.load_calendar(from.slice(0, 10), last)?.then(update);
	}

	/** What the edited dates do, as [kind, text], or whom the saved ones clash with. */
	move_notes() {
		const { timeline } = this.view;
		const [task, from, to] = this.edited_dates();
		if (task) return timeline.check_move(task, from, to);
		const { start, end, done, stopped } = this.task;
		if (!start || done || stopped) return [];
		// the links below say it themselves
		const order = this.view.has_links ? [] : timeline.order_notes(this.task);
		return [...order, ...timeline.clashes_of(this.task, start, end)];
	}

	/** [task, start, end] when its dates are edited, else []. */
	edited_dates() {
		const { start, end } = this.field_map;
		const edited = this.edited_fields();
		if (!edited.includes(start) && !edited.includes(end)) return [];
		const from = this.draft_date(start);
		const to = (this.view.has_end_field && this.draft_date(end)) || from;
		return from && to ? [this.task, from, to] : [];
	}

	/** What this waits for and what waits for it, from the rows loaded; a clash shows first. */
	render_links() {
		if (!this.view.has_links) return;
		const { timeline } = this.view;
		const id = String(this.task.id);
		const loaded = new Map(this.view.tasks.map((task) => [String(task.id), task]));
		const parent_field = this.view.meta.nsm_parent_field;
		const waits_for = (this.task.depends_on || [])
			.map(
				(name) =>
					loaded.get(name) || { id: name, name, ...this.linked.get(name), missing: true }
			)
			.filter((task) => !parent_field || task.values?.[parent_field] !== id);
		const holds_up = this.view.tasks.filter((task) => task.depends_on?.includes(id));
		for (const task of this.dependents || []) {
			if (!loaded.has(String(task.id))) holds_up.push({ ...task, missing: true });
		}
		// also the rows that those move in turn
		for (const [name, { pushed }] of timeline.preview || []) {
			const task = pushed && loaded.get(name);
			if (task && !holds_up.includes(task)) holds_up.push(task);
		}
		const start = this.draft_date(this.field_map.start);
		const blocker = waits_for
			.filter((task) => task.end && start && timeline.overlaps(task.end, start))
			.sort((a, b) => moment(b.end).diff(moment(a.end)))[0];

		const parts = [];
		if (blocker && this.task.editable) parts.push(this.clash_note(blocker));
		if (waits_for.length) {
			parts.push(
				this.link_list(__("Waits for"), waits_for, (task) =>
					task.end ? __("ends {0}", [timeline.format(task.end)]) : ""
				)
			);
		}
		if (holds_up.length) {
			parts.push(
				this.link_list(__("Holds up"), holds_up, (task) => {
					const moved = timeline.preview?.get(String(task.id));
					if (moved) {
						const format = ({ start, end }) =>
							timeline.format_days(start, (!task.point && end) || start);
						return [__("{0} → {1}", [format(task), format(moved)]), "warning"];
					}
					return task.start ? __("starts {0}", [timeline.format(task.start)]) : "";
				})
			);
		}
		for (const part of parts) {
			part.querySelectorAll("[data-clash]").forEach((el) => {
				el.classList.toggle("clash", el.dataset.clash === String(blocker?.id));
			});
		}
		this.fill(this.links_el, parts);
	}

	/** Again after each save of the document, which can change what its form locks. */
	load_locks() {
		const key = `${this.task.id} ${this.item().modified}`;
		if (this.locks_key === key) return;
		this.locks_key = key;
		// the request has shown its error; a save checks again
		this.view.load_locks(this.task.id).catch(() => {});
	}

	/** The ones it waits for that the timeline doesn't have, again after the view loads its rows. */
	load_linked() {
		this.load_dependents();
		const loaded = new Set(this.view.tasks.map((task) => String(task.id)));
		const names = (this.task.depends_on || []).filter((name) => !loaded.has(name));
		const { refresh_asked, group_refresh_id } = this.view;
		const key = JSON.stringify([this.task.id, names, refresh_asked, group_refresh_id]);
		if (!names.length) return;
		this.load_once(
			"linked_key",
			key,
			() => this.view.fetch_tasks(names),
			(tasks) => (this.linked = new Map(tasks.map((task) => [String(task.id), task])))
		);
	}

	load_dependents() {
		const { refresh_asked, group_refresh_id } = this.view;
		const key = JSON.stringify([this.task.id, refresh_asked, group_refresh_id]);
		this.load_once(
			"dependents_key",
			key,
			() => {
				this.dependents = null;
				return this.view.fetch_dependents(String(this.task.id));
			},
			(tasks) => (this.dependents = tasks)
		);
	}

	load_once(key_name, key, fetch, apply) {
		if (this[key_name] === key) return;
		this[key_name] = key;
		fetch().then(
			(tasks) => {
				if (this[key_name] !== key || !this.task) return;
				apply(tasks);
				this.update_state();
			},
			// the request has shown its error, and what was loaded stays
			() => {}
		);
	}

	/** A date being edited, as the timeline shows it. */
	draft_date(fieldname) {
		return this.view.shown_date(fieldname, this.draft[fieldname]);
	}

	clash_note(blocker) {
		const { timeline } = this.view;
		const end = timeline.has_whole_days(blocker)
			? wall_time(blocker.end).add(1, "day").startOf("day")
			: wall_time(blocker.end);
		// not on a day off
		const begin = timeline.working_day(end, 1, timeline.own_off(this.task));
		return frappe.ui.alert({
			title: __("Starts before one it waits for"),
			description: __("{0} ends {1}.", [blocker.name, timeline.format(blocker.end)]),
			theme: "red",
			primary_action: {
				label: __("Start on {0}", [timeline.format(begin)]),
				onclick: () => this.start_on(begin),
			},
		})[0];
	}

	/** A new start moves the end too, so the length stays. */
	move_end(was) {
		const { start, end } = this.field_map;
		const now = this.draft_date(start);
		const control = this.controls[end];
		if (!this.view.has_end_field || !was || !now || !this.draft[end] || !control) return;
		if (control.df.read_only || !this.can_change(end)) return;
		// an end that is already wrong stays: the new start may be what puts it right
		if (wall_time(this.draft_date(end)).isBefore(wall_time(was))) return;
		const minutes = wall_time(now).diff(wall_time(was), "minutes");
		const moved = wall_time(this.draft_date(end)).add(minutes, "minutes");
		this.draft[end] = this.view.saved_date(
			end,
			moved.format(this.date_format),
			this.draft[end]
		);
		this.set_control(control, this.draft[end]);
	}

	start_on(begin) {
		const { start } = this.field_map;
		const was = this.draft_date(start);
		this.draft[start] = this.view.saved_date(start, begin, this.draft[start]);
		this.move_end(was);
		this.update();
		this.show_dates();
	}

	/** Goes to the dates edited here when the bar has left the screen. */
	show_dates() {
		const { view, task } = this;
		const [, start = task.start, end = task.end] = this.edited_dates();
		if (!start || view.timeline.shows_dates(task, start, end) || !view.can_reach(start))
			return;
		view.timeline.show_row(task.id);
		view.go_to(start, { rows: false, pinned: this.item() });
	}

	get date_format() {
		return this.view.datetime ? frappe.defaultDatetimeFormat : frappe.defaultDateFormat;
	}

	leave_note(range) {
		return frappe.ui.alert({
			title: __("{0} is on leave {1} ({2})", [
				frappe.user_info(range.user).fullname,
				this.view.timeline.format_days(range.from, range.to),
				range.label,
			]),
			icon: "plane",
			theme: "yellow",
		})[0];
	}

	/** The latest date changes of this document, newest first, from the Version log. */
	load_history() {
		if (!this.view.meta.track_changes) return;
		const id = String(this.task.id);
		const key = `${id} ${this.item().modified}`;
		if (this.history?.id === id) this.render_history(this.history.log);
		if (this.history?.key === key || this.history_for === key) return;
		this.history_for = key;
		this.view
			.fetch_date_changes([this.task.id], { since: "2000-01-01", limit: HISTORY_LIMIT })
			.then(
				({ changes }) => changes[id] || [],
				// the request already showed its error; a new save tries again
				() => (this.history?.id === id ? this.history.log : [])
			)
			.then((log) => {
				if (this.history_for !== key) return;
				this.history_for = null;
				this.history = { id, key, log };
				if (String(this.task?.id) === id) this.render_history(log);
			});
	}

	render_history(log) {
		if (!log.length) return this.fill(this.history_el, []);
		const { start, end } = this.field_map;
		const saves = new Map();
		for (const change of log) {
			const key = `${change.on}|${change.by}`;
			if (!saves.has(key))
				saves.set(key, { on: change.on, by: change.by, was: {}, now: {} });
			saves.get(key).was[change.field] = this.view.shown_date(change.field, change.old);
			saves.get(key).now[change.field] = this.view.shown_date(change.field, change.new);
		}
		const list = document.createElement("div");
		list.append(this.make("p", "gantt-panel-link-title", __("Date changes")));
		for (const save of [...saves.values()].reverse()) {
			const was_start = save.was[start];
			const was_end = save.was[end];
			const timeline = this.view.timeline;
			const was =
				was_start && was_end
					? __("was {0}", [timeline.format_range(was_start, was_end)])
					: was_start
					? __("start was {0}", [timeline.format(was_start)])
					: was_end
					? __("end was {0}", [timeline.format(was_end)])
					: "";
			const [now_start, now_end] = [save.now[start], save.now[end]];
			const now =
				now_start && now_end
					? timeline.format_range(now_start, now_end)
					: timeline.format(now_start || now_end);
			const when = frappe.datetime.prettyDate(save.on);
			const row = this.make("div", "gantt-panel-change");
			const user = frappe.user_info(save.by);
			const body = this.make("div", "gantt-panel-change-body");
			body.append(
				this.make(
					"div",
					"gantt-panel-change-text",
					was
						? __("{0} moved it · {1}", [user.fullname, when])
						: __("{0} set the dates · {1}", [user.fullname, when])
				),
				this.make("div", "gantt-panel-link-meta", was || __("to {0}", [now]))
			);
			row.append(
				$(
					frappe.ui.avatar.html({
						label: user.fullname,
						image: user.image,
						size: "xs",
					})
				)[0],
				body
			);
			list.append(row);
		}
		this.fill(this.history_el, [list]);
	}

	link_list(title, tasks, meta) {
		const list = document.createElement("div");
		list.append(this.make("p", "gantt-panel-link-title", title));
		for (const task of tasks) {
			const row = this.link_row(task, meta(task), () => {
				const moved = this.view.timeline.preview?.get(String(task.id));
				// the dates being edited stay
				if (moved) return this.view.show_dates_of(task, moved.start);
				if (task.missing) return frappe.set_route("Form", this.view.doctype, task.id);
				return this.view.select_task(task);
			});
			row.dataset.clash = String(task.id);
			list.append(row);
		}
		return list;
	}

	/** `meta` is its text, or [text, kind] for a note's colour. */
	link_row(task, meta, onclick) {
		const row = this.make("button", "gantt-panel-link");
		row.type = "button";
		const [text, kind] = Array.isArray(meta) ? meta : [meta];
		// a note's longer text would squeeze the name away
		if (kind) row.classList.add("stacked");
		const head = this.make("span", "gantt-panel-link-head");
		if (task.state) head.append(this.make("span", `gantt-key-dot state-${task.state}`));
		head.append(this.make("span", "gantt-panel-link-name ellipsis", task.name));
		row.append(
			head,
			this.make("span", `gantt-panel-link-meta ${kind ? `gantt-note ${kind}` : ""}`, text)
		);
		if (task.late_days > 0) {
			row.append(
				this.make("span", "gantt-panel-link-late", __("{0}d late", [task.late_days]))
			);
		}
		row.addEventListener("click", onclick);
		return row;
	}

	duration_text() {
		const { start, end } = this.field_map;
		if (!this.view.has_end_field) return "";
		const dates = [start, end].map((fieldname) => this.draft_date(fieldname));
		if (!dates[0] || !dates[1]) return "";
		const [from, to] = dates.map(wall_time);
		if (to.isBefore(from)) return __("The end is before the start");
		const { timeline } = this.view;
		if (timeline.has_whole_days({ start: dates[0], end: dates[1] })) {
			const days = to.diff(from, "days") + 1;
			const working = timeline.working_days(from, to, timeline.own_off(this.task));
			if (working === null || working === days)
				return days === 1 ? __("1 day") : __("{0} days", [days]);
			return days === 1
				? __("1 day, {0} working", [working])
				: __("{0} days, {1} working", [days, working]);
		}
		const seconds = to.diff(from, "minutes") * 60;
		return (
			frappe.utils.get_formatted_duration(seconds, { hide_seconds: 1 }) || __("0 minutes")
		);
	}

	cancel() {
		this.reset_draft();
		this.refresh();
		this.show_dates();
	}

	save() {
		if (!this.is_dirty()) return this.update_state();
		const draft = this.draft;
		const id = this.task.id;
		const values = {};
		const previous = {};
		for (const fieldname of this.edited_fields()) {
			values[fieldname] = draft[fieldname];
			previous[fieldname] = this.loaded[fieldname];
		}
		const { task } = this;
		const warning = this.move_notes()
			.filter(([kind]) => kind !== "moved")
			.map(([, text]) => text)
			.join(", ");
		this.saving = draft;
		this.sent = values;
		this.update_state();
		this.view.save_dates(task, values, previous, warning).then((saved) => {
			if (this.saving === draft) this.saving = null;
			// another document, or this one opened again
			if (this.draft !== draft) {
				if (!saved && !this.is_dirty()) this.show_failed(task, draft);
				return;
			}
			if (saved) {
				if (!this.view.get_item(id)) Object.assign(this.last_item, values);
				const now = this.saved_values();
				for (const [fieldname, value] of Object.entries(values)) {
					if (!this.differs(fieldname, draft[fieldname], value))
						draft[fieldname] = now[fieldname];
					this.loaded[fieldname] = now[fieldname];
					delete this.before_edit[fieldname];
				}
			}
			this.refresh();
		});
	}

	/** Opens a row again with the edits of a save that failed after the panel moved on. */
	show_failed(task, draft) {
		this.show(task, {
			on_show: () => {
				for (const fieldname of Object.keys(draft)) {
					if (this.differs(fieldname, draft[fieldname], this.loaded[fieldname])) {
						this.draft[fieldname] = draft[fieldname];
					}
				}
				this.refresh();
			},
		});
	}

	list_head(title) {
		const head = this.make("div", "gantt-panel-head");
		head.append(
			this.make("span", "gantt-panel-heading", title),
			this.button({ icon: "x", tooltip: __("Close"), onclick: () => this.close() })
		);
		return head;
	}

	render_list(title, lines, note) {
		const body = this.make("div", "gantt-panel-body gantt-panel-list");
		body.append(...lines);
		if (note != null) body.append(this.make("p", "text-sm text-ink-gray-5", note));
		this.el.append(this.list_head(title), body);
	}

	render_outside() {
		const { rows, mode, view } = this;
		const tasks = (rows || []).map((row) => view.make_task(row));
		const has_repeats = view.add_ids_to_names(tasks);
		const lines = tasks.map((task, i) => {
			const dates = view.timeline.format_days(task.start, task.end);
			const has_id = has_repeats || view.column_keys.includes("id");
			const line = this.link_row(task, has_id ? `${task.id} · ${dates}` : dates, () =>
				view.show_outside(rows[i], mode)
			);
			if (!(task.late_days > 0))
				$(line).children().last().append(view.timeline.late_html(task));
			if (has_id) {
				line.classList.add("stacked");
				line.firstChild.append(...line.querySelectorAll(".gantt-panel-link-late"));
			}
			return line;
		});
		const empty = rows ? __("There are no rows here now.") : __("Loading...");
		this.render_list(this.title, lines, rows?.length ? null : empty);
	}

	render_moved() {
		const { view } = this;
		const { moved } = view;
		const lines = this.rows.map((move) => {
			const task = view.tasks.find((task) => task.id === move.name);
			const dates = this.move_text(move, task?.point);
			const line = this.link_row(task || { name: move.title }, dates, () =>
				view.show_moved(move)
			);
			line.classList.add("stacked");
			return line;
		});
		const note =
			moved.hidden || moved.others ? view.move_description({ ...moved, linked: 0 }) : null;
		this.render_list(this.title, lines, note);
		if (!moved.can_undo) return;
		const footer = this.make("div", "gantt-panel-footer");
		const undo = this.button({
			label: __("Undo all"),
			variant: "subtle",
			disabled: moved.undoing,
			onclick: () => view.undo(moved),
		});
		footer.append(undo);
		this.el.append(footer);
	}

	/** The old and new dates; with the times when those changed. */
	move_text({ old, new: moved }, point) {
		const { timeline } = this.view;
		const [was, now] = [old, moved].map((values) => this.view.move_dates(values));
		const times = ({ start, end }) => [start, end].map((date) => date?.slice(11)).join();
		const format =
			!was.start || times(was) === times(now)
				? ({ start, end }) => timeline.format_days(start, end)
				: ({ start, end }) => timeline.format_range(start, end, point);
		return __("{0} → {1}", [was.start ? format(was) : __("no dates"), format(now)]);
	}

	render_without_dates() {
		const lines = this.rows.map((row) => {
			const line = this.make("div", "gantt-panel-row");
			const name = this.make("button", "gantt-panel-row-title ellipsis", row.title);
			name.type = "button";
			name.addEventListener("click", () =>
				frappe.set_route("Form", this.view.doctype, row.name)
			);
			line.append(name);
			if (row.editable) {
				line.append(
					this.button({
						label: __("From today"),
						size: "xs",
						onclick: () => this.view.plan_from_today(row),
					})
				);
			}
			return line;
		});
		const empty = this.rows.length ? null : __("Everything here has dates.");
		this.render_list(__("Without dates"), lines, empty);
	}

	button(opts) {
		return frappe.ui.button({ variant: "ghost", ...opts })[0];
	}

	make(tag, class_name, text) {
		const el = document.createElement(tag);
		el.className = class_name;
		if (text != null) el.textContent = text;
		return el;
	}
};
