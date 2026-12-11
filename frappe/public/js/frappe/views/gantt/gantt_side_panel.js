import { wall_time } from "./gantt_timeline.js";

frappe.provide("frappe.views");

// how many saves of a document its date changes go back
const HISTORY_LIMIT = 20;

/**
 * The Gantt view's side panel for one document: its dates and progress as a draft, saved only
 * with Save, plus the DocType's own Gantt popup content.
 */
frappe.views.GanttSidePanel = class GanttSidePanel {
	/**
	 * @param {Object} opts
	 * @param {frappe.views.GanttView} opts.view
	 * @param {Element} opts.parent
	 */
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
		if (frappe.is_mobile()) {
			// before the router, which would show the page again
			addEventListener("popstate", this.on_back, true);
			this.view.$page.on("hide", () => (this.back_entry = false));
		}
	}

	/** On a phone the panel fills the screen, so Back closes it before it leaves the page. */
	add_back_entry() {
		if (this.back_entry) return;
		this.back_entry = true;
		history.pushState(history.state, "", location.href);
	}

	on_back = (e) => {
		if (this.leaving_back_entry) {
			this.leaving_back_entry = false;
			e.stopImmediatePropagation();
			return;
		}
		if (!this.back_entry) return;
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
		this.leaving_back_entry = true;
		history.back();
	}

	get open() {
		return !this.el.hidden;
	}

	get field_map() {
		return this.view.calendar_settings.field_map;
	}

	get progress_field() {
		const fieldname = this.field_map.progress;
		if (typeof fieldname !== "string") return null;
		const df = frappe.meta.get_docfield(this.view.doctype, fieldname);
		return df ? fieldname : null;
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

	/** How much of the timeline the panel floats over: a laptop's screen has no room beside it. */
	covered_width() {
		if (this.el.hidden || !matchMedia("(min-width: 768px) and (max-width: 1279.98px)").matches)
			return 0;
		return this.el.offsetWidth;
	}

	open_panel({ keyboard } = {}) {
		if (frappe.is_mobile()) this.add_back_entry();
		if (!this.open) {
			this.el.hidden = false;
			// the edges at the right move clear of it
			this.view.timeline?.on_scroll();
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

	/**
	 * Shows a document; asks first when the open one has changes that are not saved.
	 * `keyboard` moves the focus here; closing moves it back to the row. `on_show` runs once it shows.
	 */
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
			const { rows_id } = this;
			this.view.fetch_outside().then(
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
		this.drop_back_entry();
		this.view.timeline?.set_preview(null);
		this.view.timeline?.on_scroll();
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
				proceed();
			},
			null,
			__("Discard"),
			__("Keep editing")
		);
		dialog.$wrapper.one("hidden.bs.modal", () =>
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
		if (this.progress_field) values[this.progress_field] = item[this.progress_field] || 0;
		return values;
	}

	reset_draft() {
		this.loaded = this.saved_values();
		this.draft = { ...this.loaded };
		this.before_edit = {};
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
		if (fieldname === this.progress_field) return Number(a || 0) !== Number(b || 0);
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
		const progress = this.progress_field;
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
		this.update_info();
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
		const { task } = this;
		const item = this.item();
		const info = [this.make("h3", "gantt-panel-title", task.name)];
		const [status] = frappe.get_indicator(item, this.view.doctype) || [];
		if (status) {
			const line = this.make("div", "gantt-panel-status");
			// coloured as its bar is
			line.append($(frappe.ui.badge.html({ label: status, theme: task.tone }))[0]);
			const [reason] = this.view.timeline?.late_of(task) || [];
			if (reason)
				line.append(this.make("span", `gantt-note ${reason[0]} ellipsis`, reason[1]));
			info.push(line);
		}
		if (!task.editable) info.push(this.lock_note(item));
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

	/** Shows the draft's values, except in a field that is in use. */
	/** The fields the list shows, and who it is assigned to. */
	update_details() {
		const item = this.item();
		const unset = (df) =>
			item[df.fieldname] == null ||
			item[df.fieldname] === "" ||
			(df.fieldtype === "Rating" && !item[df.fieldname]);
		const rows = this.view
			.detail_fields()
			.filter((df) => !unset(df))
			.map((df) => [
				__(df.label, null, this.view.doctype),
				frappe.format(item[df.fieldname], df, null, item),
			]);
		const people = this.task.assigned.map((user) => frappe.user.full_name(user)).join(", ");
		if (people) {
			rows.unshift([__("Assigned To"), frappe.utils.escape_html(people)]);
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
		if (fieldname !== this.progress_field && !value) {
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
					fieldname === this.progress_field
						? value
						: this.view.timeline.format(this.view.shown_date(fieldname, value)),
				]
			)
		);
	}

	lock_note(item) {
		return frappe.ui.alert({ title: this.lock_text(item), icon: "lock" })[0];
	}

	lock_text(item) {
		const { date_fields, locks, doctype } = this.view;
		const { fieldnames = [] } = locks.get(String(item.name)) || {};
		const locked = fieldnames.find((name) => date_fields.includes(name));
		const once = date_fields
			.map((name) => frappe.meta.get_docfield(doctype, name))
			.find((df) => df?.set_only_once);
		let title = __("You can't change these dates.");
		if (item.docstatus === 2) {
			title = __("Cancelled. The dates can't change.");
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
				},
			},
			parent: wrapper,
			// without one, a Datetime takes going back to its last value as no change
			doc: {},
			render_input: true,
		});
		this.controls[fieldname] = control;
		if (fieldname === this.progress_field && !read_only) this.add_slider(wrapper, control);
		this.set_control(control, this.draft[fieldname]);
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
		const can_save = dirty && !this.is_saving();
		if (this.unsaved_el) this.unsaved_el.hidden = !dirty;
		this.warn_on_leave(dirty);
		if (this.save_button) this.save_button.disabled = !can_save;
		if (this.cancel_button) this.cancel_button.disabled = !can_save;
		if (this.task) this.view.timeline?.set_preview(...this.edited_dates());
		if (this.duration_el) this.render_duration();
		if (this.links_el) this.render_links();
	}

	/** The length, then what a drag to the edited dates would say. */
	render_duration() {
		const parts = [this.duration_text()].filter(Boolean);
		for (const [kind, text] of this.move_notes().filter(([kind]) => kind !== "late")) {
			if (parts.length) parts.push(" · ");
			parts.push(
				this.make("span", `gantt-note ${kind === "moved" ? "warning" : kind}`, text)
			);
		}
		this.duration_el.replaceChildren(...parts);
	}

	/** What the edited dates do, as [kind, text], or nothing when they aren't edited. */
	move_notes() {
		const [task, from, to] = this.edited_dates();
		return task ? this.view.timeline.check_move(task, from, to) : [];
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
		if (typeof this.field_map.depends_on !== "string") return;
		const { timeline } = this.view;
		const id = String(this.task.id);
		const loaded = new Map(this.view.tasks.map((task) => [String(task.id), task]));
		const waits_for = (this.task.depends_on || []).map(
			(name) =>
				loaded.get(name) || { id: name, name, ...this.linked.get(name), missing: true }
		);
		const holds_up = this.view.tasks.filter((task) => task.depends_on?.includes(id));
		for (const task of this.dependents || []) {
			if (!loaded.has(String(task.id))) holds_up.push({ ...task, missing: true });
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
						const dates = [timeline.format(moved.start), timeline.format(task.start)];
						return [__("starts {0}, was {1}", dates), "warning"];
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

	/**
	 * Loads the names and dates of the ones it waits for that the timeline doesn't have, again
	 * after the view loads its rows.
	 */
	load_linked() {
		this.load_dependents();
		const loaded = new Set(this.view.tasks.map((task) => String(task.id)));
		const names = (this.task.depends_on || []).filter((name) => !loaded.has(name));
		const { refresh_asked, group_refresh_id } = this.view;
		const key = JSON.stringify([this.task.id, names, refresh_asked, group_refresh_id]);
		if (!names.length || this.linked_key === key) return;
		this.linked_key = key;
		this.view.fetch_tasks(names).then(
			(tasks) => {
				if (this.linked_key !== key || !this.task) return;
				this.linked = new Map(tasks.map((task) => [String(task.id), task]));
				this.update_state();
			},
			// the request has shown its error, and the names stay
			() => {}
		);
	}

	load_dependents() {
		const { refresh_asked, group_refresh_id } = this.view;
		const key = JSON.stringify([this.task.id, refresh_asked, group_refresh_id]);
		if (this.dependents_key === key) return;
		this.dependents_key = key;
		this.dependents = null;
		this.view.fetch_dependents(String(this.task.id)).then(
			(tasks) => {
				if (this.dependents_key !== key || !this.task) return;
				this.dependents = tasks;
				this.update_state();
			},
			() => {}
		);
	}

	/** A date being edited, as the timeline shows it. */
	draft_date(fieldname) {
		return this.view.shown_date(fieldname, this.draft[fieldname]);
	}

	clash_note(blocker) {
		const { timeline } = this.view;
		const end = this.view.datetime
			? wall_time(blocker.end)
			: wall_time(blocker.end).add(1, "day").startOf("day");
		// not on a day off
		const begin = timeline.working_day(end);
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
		const format = this.view.datetime
			? frappe.defaultDatetimeFormat
			: frappe.defaultDateFormat;
		const minutes = wall_time(now).diff(wall_time(was), "minutes");
		const moved = wall_time(this.draft_date(end)).add(minutes, "minutes").format(format);
		this.draft[end] = this.view.saved_date(end, moved, this.draft[end]);
		this.set_control(control, this.draft[end]);
	}

	/** Moves the start there, and the end with it. */
	start_on(begin) {
		const { start, end } = this.field_map;
		const format = this.view.datetime
			? frappe.defaultDatetimeFormat
			: frappe.defaultDateFormat;
		const set = (fieldname, date) => {
			const shown = date.format(format);
			this.draft[fieldname] = this.view.saved_date(fieldname, shown, this.draft[fieldname]);
		};
		if (this.view.has_end_field && this.draft[end]) {
			const length = wall_time(this.draft_date(end)).diff(
				wall_time(this.draft_date(start)),
				"minutes"
			);
			set(end, wall_time(begin).add(length, "minutes"));
		}
		set(start, begin);
		this.update();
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
			if (!saves.has(key)) saves.set(key, { on: change.on, by: change.by, was: {} });
			saves.get(key).was[change.field] = this.view.shown_date(change.field, change.old);
		}
		const list = this.make("div", "gantt-panel-link-list");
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
			const row = this.make("div", "gantt-panel-change");
			const user = frappe.user_info(save.by);
			const body = this.make("div", "gantt-panel-change-body");
			body.append(
				this.make(
					"div",
					"gantt-panel-change-text",
					__("{0} moved it · {1}", [user.fullname, frappe.datetime.prettyDate(save.on)])
				),
				this.make("div", "gantt-panel-link-meta", was)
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
		const list = this.make("div", "gantt-panel-link-list");
		list.append(this.make("p", "gantt-panel-link-title", title));
		for (const task of tasks) {
			const row = this.link_row(task, meta(task), () =>
				task.missing
					? frappe.set_route("Form", this.view.doctype, task.id)
					: this.view.select_task(task)
			);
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
		if (task.state) row.append(this.make("span", `gantt-key-dot state-${task.state}`));
		row.append(
			this.make("span", "gantt-panel-link-name ellipsis", task.name),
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

	/** How many of the row's own days off fall between the dates; null when it has none. */
	own_days_off(from, to) {
		const ranges = this.view.calendar?.off?.[String(this.task.id)];
		if (!ranges) return null;
		const [first, last] = [from, to].map((day) => day.format("YYYY-MM-DD"));
		return ranges.reduce((sum, range) => {
			const start = range.from > first ? range.from : first;
			const end = range.to < last ? range.to : last;
			return start > end ? sum : sum + frappe.datetime.get_day_diff(end, start) + 1;
		}, 0);
	}

	duration_text() {
		const { start, end } = this.field_map;
		if (!this.view.has_end_field) return "";
		const dates = [start, end].map((fieldname) => this.draft_date(fieldname));
		if (!dates[0] || !dates[1]) return "";
		const [from, to] = dates.map(wall_time);
		if (to.isBefore(from)) return __("The end is before the start");
		if (!this.view.datetime) {
			const days = to.diff(from, "days") + 1;
			const off = this.own_days_off(from, to);
			const working = off === null ? this.view.timeline.working_days(from, to) : days - off;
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
	}

	save() {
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

	render_outside() {
		const { rows, mode, view } = this;
		const body = this.make("div", "gantt-panel-body gantt-panel-list");
		for (const row of rows || []) {
			const task = view.make_task(row);
			const dates = view.timeline.format_days(task.start, task.end);
			const line = this.link_row(task, dates, () => void view.show_outside(row, mode));
			$(line).children().last().append(view.timeline.late_html(task));
			body.append(line);
		}
		if (!rows?.length) {
			const text = rows ? __("There are no rows here now.") : __("Loading...");
			body.append(this.make("p", "text-sm text-ink-gray-5", text));
		}
		this.el.append(this.list_head(this.title), body);
	}

	render_moved() {
		const { view } = this;
		const { moved } = view;
		const body = this.make("div", "gantt-panel-body gantt-panel-list");
		for (const move of this.rows) {
			const task = view.tasks.find((task) => task.id === move.name);
			const dates = this.move_text(move, task?.point);
			const line = this.link_row(task || { name: move.title }, dates, () =>
				view.show_moved(move)
			);
			line.classList.add("stacked");
			body.append(line);
		}
		if (moved.hidden || moved.others) {
			const text = view.move_description({ ...moved, linked: 0 });
			body.append(this.make("p", "text-sm text-ink-gray-5", text));
		}
		this.el.append(this.list_head(this.title), body);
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
		const body = this.make("div", "gantt-panel-body gantt-panel-list");
		for (const row of this.rows) {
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
			body.append(line);
		}
		if (!this.rows.length) {
			body.append(
				this.make("p", "text-sm text-ink-gray-5", __("Everything here has dates."))
			);
		}
		this.el.append(this.list_head(__("Without dates")), body);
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
