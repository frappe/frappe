import { icon_html, touch_screen } from "./utils.js";

frappe.provide("frappe.ui");

const COMPONENT = "MultiCombobox";
// a pill label narrower than this shows no more than two letters
const MIN_LABEL_WIDTH = 32;

function to_option(entry) {
	if (entry && typeof entry === "object") {
		const value = entry.value == null ? entry.label : entry.value;
		return {
			...entry,
			value,
			label: entry.label == null ? String(value) : String(entry.label),
		};
	}
	return { value: entry, label: String(entry) };
}

function in_view(el, box) {
	const row = el.getBoundingClientRect();
	const area = box.getBoundingClientRect();
	return row.top >= area.top - 1 && row.bottom <= area.bottom + 1;
}

/**
 * @typedef {Object} MultiComboboxOpts
 * Everything ComboboxOpts takes, with these changes:
 * @property {Array} [value] Initial values, as plain values or { value, label } options.
 * @property {boolean} [short_count=false] Count the values that don't fit as +N, not +N more (grid cells).
 * @property {boolean} [as_text=false] Show the values as comma-separated text on one line, the rest as +N, instead of pills.
 * @property {function} [pill_href] Called with a value; its pill links there.
 * @property {function} [pill_avatar] Called before pills are drawn; true shows the avatars of options with an image or avatar.
 * @property {HTMLElement} [inline] Show the search box (`input`) and the list in this element, always open, without the field, the popover and the count under the list. A pick keeps the search text, Enter picks only after typing or moving and never removes a picked value named by the text, and Escape and Tab are left to the page. Call close("destroy") when the element goes away.
 * @property {boolean} [pin_selected=true] List the picked values first.
 * @property {function} [on_change] Called with (values, option, { added }); may return a promise for the field's write, which Ctrl+S waits for.
 */

/**
 * Pick several values: a pill per value in the field, on one line, and a search box in the panel.
 * The panel stays open while picking; Esc, Tab or a click outside closes it.
 * @example
 * new frappe.ui.MultiCombobox({
 *     options: ["Open", "Working", "Closed"],
 *     on_change: (values) => this.set_statuses(values),
 * });
 */
frappe.ui.MultiCombobox = class MultiCombobox extends frappe.ui.Combobox {
	/** @param {MultiComboboxOpts} opts */
	constructor(opts = {}) {
		// Tab only leaves; the pills and Clear all replace the × button
		super({
			...opts,
			value: null,
			value_input: true,
			panel_search: true,
			tab_selects: false,
			clear_button: false,
		});
		this.set_value(opts.value || []);
		if (opts.inline) this.open();
	}

	// ---- trigger ----

	make_trigger() {
		this.values = [];
		this.picked = new Map(); // value -> option shown on its pill
		this.pinned = []; // values listed under Selected while the panel is open
		super.make_trigger();
		const t = this.trigger_el;
		t.classList.add("es-combobox--multi");
		t.toggleAttribute("data-as-text", !!this.opts.as_text);

		this.pills_el = document.createElement("span");
		this.pills_el.className = "es-combobox__pills flex flex-1 min-w-0 items-center gap-1";
		this.value_el.replaceWith(this.pills_el);
		this.value_el.classList.remove("truncate");
		this.more_el_pill = $(MultiCombobox.pill_html("", { css_class: "es-combobox__more" }))[0];
		this.more_el_pill.hidden = true;
		this.pills_el.append(this.more_el_pill, this.value_el);
		if (this.opts.as_text) {
			// screen readers get the values from values_text_el
			this.text_el = document.createElement("span");
			this.text_el.className = "es-combobox__text truncate";
			this.text_el.setAttribute("aria-hidden", "true");
			this.count_el = document.createElement("span");
			this.count_el.className = "es-combobox__count";
			this.count_el.setAttribute("aria-hidden", "true");
			this.pills_el.prepend(this.text_el, this.count_el);
		}
		// screen readers are on the input, so it describes the picked values
		this.values_text_el = document.createElement("span");
		this.values_text_el.className = "sr-only";
		this.values_text_el.id = `${this.id}-values`;
		t.appendChild(this.values_text_el);
		this.input_el.setAttribute("aria-describedby", this.values_text_el.id);

		this.pills_el.addEventListener("pointerdown", (e) => {
			this.pill_touch = e.pointerType === "touch";
			// keep focus where it is, and don't count it as a press on the field
			if (e.target.closest("[data-remove]")) e.preventDefault();
			// a finger on a linked pill reaches the field and opens its list
			if (e.target.closest("[data-remove]") || (e.target.closest("a") && !this.pill_touch)) {
				e.stopPropagation();
			}
		});
		this.pills_el.addEventListener("click", (e) => {
			const remove = e.target.closest("[data-remove]");
			if (remove) {
				e.preventDefault();
				e.stopPropagation();
				if (!this.disabled) this.remove_value(this.values[Number(remove.dataset.remove)]);
			} else if (e.target.closest("a")) {
				// the desk's link handler must not get it
				e.stopPropagation();
				// a tap on a phone opens the list: the record would leave the unsaved form
				if (this.pill_touch) {
					e.preventDefault();
					this.trigger_el.click();
				}
			}
		});
		// Backspace on the closed field removes the last pill
		t.addEventListener(
			"keydown",
			(e) => {
				if (this.is_open || this.disabled || e.isComposing || !this.values.length) return;
				if (e.key !== "Backspace" && e.key !== "Delete") return;
				e.preventDefault();
				e.stopPropagation();
				this.remove_last();
			},
			true
		);

		// keeps watching while detached: filter rows and grid cells are moved, not only removed
		this.fit_observer = new ResizeObserver(() => this.fit_pills());
		this.fit_observer.observe(t);
	}

	on_value_input(e) {
		const typing = e.isComposing || e.inputType === "insertCompositionText";
		if (!typing && e.inputType.startsWith("delete")) {
			e.preventDefault();
			if (!this.disabled && !this.is_open) this.remove_last();
			return;
		}
		super.on_value_input(e);
	}

	set_disabled(disabled) {
		super.set_disabled(disabled);
		// no × on the pills of a disabled field
		if (this.pills_el) this.set_display();
	}

	set_display() {
		if (!this.pills_el) return;
		for (const el of this.pills_el.querySelectorAll(".es-combobox__pill")) el.remove();
		if (!this.opts.as_text) {
			const avatars = !!this.opts.pill_avatar?.();
			this.more_el_pill.before(
				...this.values.map((value, index) => this.make_pill(value, index, avatars))
			);
		}
		this.values_text_el.textContent = this.labels().join(", ");
		this.input_el.value = "";
		if (this.opts.placeholder != null && !this.is_open) {
			this.input_el.placeholder = this.opts.placeholder;
		}
		this.value_el.toggleAttribute("data-placeholder", !this.values.length);
		this.trigger_el.toggleAttribute("data-has-values", !!this.values.length);
		this.prefix_el.hidden = true;
		this.fit_pills();
	}

	// the field's keys and clicks work the pills, so a pill is no tab stop of its own
	make_pill(value, index, avatars) {
		const option = this.picked.get(value) || to_option(value);
		const with_avatar = avatars && (option.image || option.avatar);
		const pill = $(
			MultiCombobox.pill_html(option.label, {
				avatar: with_avatar ? { image: option.image, label: option.label } : null,
				dismissible: !this.disabled,
			})
		)[0];
		const href = this.opts.pill_href && this.opts.pill_href(value);
		if (href) {
			const link = document.createElement("a");
			link.href = href;
			link.tabIndex = -1;
			link.textContent = option.label;
			pill.querySelector(".es-tag__label").replaceChildren(link);
		}
		const remove = pill.querySelector(".es-tag__dismiss");
		if (remove) {
			remove.classList.add("es-combobox__pill-remove");
			remove.dataset.remove = String(index);
		}
		return pill;
	}

	labels() {
		return this.values.map((value) => (this.picked.get(value) || to_option(value)).label);
	}

	fit_pills() {
		if (!this.pills_el) return;
		if (this.opts.as_text) return this.fit_text();
		MultiCombobox.fit_one_line(this.pills_el, { short: this.opts.short_count });
	}

	// one look for pills, in the field and in grid cells
	static pill_html(label, opts = {}) {
		return frappe.ui.tag.html({
			label,
			title: label,
			variant: "outline",
			css_class: "es-combobox__pill",
			...opts,
		});
	}

	/**
	 * Hide the .es-combobox__pill children of box that don't fit on one line, counted on its .es-combobox__more.
	 * @param {{short?: boolean}} [opts] short: +N instead of +N more.
	 */
	static fit_one_line(box, { short = false } = {}) {
		const pills = [...box.querySelectorAll(".es-combobox__pill")];
		const more = box.querySelector(".es-combobox__more");
		const more_text = more.querySelector(".es-tag__label");
		pills.forEach((pill) => (pill.hidden = false));
		pills[0]?.removeAttribute("data-shrink");
		more.hidden = true;
		const overflows = () => box.scrollWidth > box.clientWidth + 1;
		const count = (n) => (short ? `+${n}` : __("+{0} more", [n]));
		let hidden = 0;
		for (let i = pills.length - 1; i > 0 && overflows(); i--) {
			pills[i].hidden = true;
			more.hidden = false;
			more_text.textContent = count(++hidden);
		}
		// only a pill left alone shrinks; sooner, it would shrink instead of hiding the others
		pills[0]?.toggleAttribute("data-shrink", hidden === pills.length - 1);
		// cut too short to read: the count alone says more
		const label = pills[0]?.querySelector(":scope > .es-tag__label");
		const cut = !!label && label.scrollWidth > label.clientWidth;
		if (cut && pills[0].hasAttribute("data-shrink") && label.clientWidth < MIN_LABEL_WIDTH) {
			pills[0].hidden = true;
			more.hidden = false;
			more_text.textContent = short ? count(++hidden) : __("{0} selected", [++hidden]);
			if (overflows()) more_text.textContent = `+${hidden}`;
		}
	}

	// as many whole values as fit, the rest counted on +N
	fit_text() {
		const labels = this.labels();
		const show = (count) => {
			this.text_el.textContent = labels.slice(0, count).join(", ");
			this.count_el.textContent = count < labels.length ? `+${labels.length - count}` : "";
		};
		const overflows = () => this.text_el.scrollWidth > this.text_el.clientWidth + 1;
		this.text_el.title = labels.join(", ");
		show(labels.length);
		if (!overflows()) return;
		let count = 1;
		while (count < labels.length - 1) {
			show(count + 1);
			if (overflows()) break;
			count++;
		}
		show(count);
	}

	// ---- value ----

	get_value() {
		return this.values.slice();
	}

	/** Set the values from code: plain values, or { value, label } options for labels not in the rows. */
	set_value(values) {
		const next = [];
		const picked = new Map();
		for (const entry of values || []) {
			if (entry == null || entry === "") continue;
			let option = to_option(entry);
			if (picked.has(option.value)) continue;
			// a plain value keeps the label already known for it
			if (typeof entry !== "object") {
				option = this.picked.get(option.value) || this.find_option(option.value) || option;
			}
			picked.set(option.value, option);
			next.push(option.value);
		}
		this.values = next;
		this.picked = picked;
		this.value = next.length ? next.slice() : null;
		this.set_display();
		this.sync_rows();
		return this;
	}

	add_value(entry) {
		const option = to_option(entry);
		if (this.picked.has(option.value)) return;
		this.values.push(option.value);
		this.picked.set(option.value, option);
		return this.changed(option, true);
	}

	remove_value(value) {
		const option = this.picked.get(value);
		if (!option) return;
		this.values = this.values.filter((v) => v !== value);
		this.picked.delete(value);
		return this.changed(option, false);
	}

	remove_last() {
		if (this.values.length) this.remove_value(this.values[this.values.length - 1]);
	}

	/** Remove every value. */
	clear() {
		if (!this.values.length) return;
		this.values = [];
		this.picked = new Map();
		this.changed(null, false);
	}

	changed(option, added) {
		this.value = this.values.length ? this.values.slice() : null;
		this.set_display();
		this.sync_rows();
		// the pills may have changed the field's height
		this.reposition();
		return this.opts.on_change && this.opts.on_change(this.get_value(), option, { added });
	}

	// ---- panel ----

	open(opts) {
		if (this.panel) return;
		this.pinned = this.values.slice();
		super.open(opts);
		if (!this.panel) return;
		this.panel.setAttribute("aria-multiselectable", "true");
		if (this.opts.inline) return;

		this.status_el = document.createElement("div");
		this.status_el.className =
			"es-combobox__status flex items-center justify-between gap-2 shrink-0 ps-3 pe-1 py-1 border-t border-outline-gray-1 text-p-sm text-ink-gray-5";
		this.status_text = document.createElement("span");
		// the list holds only rows; each row says if it is picked
		this.status_text.setAttribute("aria-hidden", "true");
		this.status_clear = frappe.ui.button({
			label: __("Clear all"),
			variant: "ghost",
			size: "xs",
			attrs: { tabindex: "-1" },
			onclick: () => {
				this.clear();
				// typed text too, so leaving doesn't add it back
				this.set_query("");
			},
		})[0];
		this.status_clear.id = `${this.id}-clear`;
		this.clear_row = {
			el: this.status_clear,
			custom: { keep_open: true, onclick: () => this.status_clear.click() },
		};
		// keep focus in the search box
		this.status_clear.addEventListener("pointerdown", (e) => e.preventDefault());
		this.status_el.append(this.status_text, this.status_clear);
		this.panel.appendChild(this.status_el);
		this.update_status();
		this.reposition();
	}

	close(reason) {
		const committed = super.close(reason);
		this.status_el = this.clear_row = null;
		return committed;
	}

	on_query(query) {
		if (this.opts.inline) query = query.trim();
		// back to no search: what's picked now moves under Selected
		if (!query) this.pinned = this.values.slice();
		super.on_query(query);
	}

	/** Replace the search text, e.g. after the typed text was added as a value. */
	set_query(query) {
		if (!this.input || !this.is_open) return;
		this.input.value = query;
		this.unlit_after_pick = !query && touch_screen();
		this.on_query(query);
	}

	update_status() {
		if (!this.status_el) return;
		const count = this.values.length;
		this.status_text.textContent = count
			? __("{0} selected", [count])
			: __("Nothing selected");
		this.status_clear.hidden = !count || this.disabled;
		if (this.status_clear.hidden && this.highlighted === this.clear_row) this.highlight(null);
	}

	// Clear all is the last stop of the arrow keys
	get nav_rows() {
		const rows = super.nav_rows;
		return this.clear_row && !this.status_clear.hidden ? [...rows, this.clear_row] : rows;
	}

	// ---- rows ----

	is_picked(option) {
		return this.picked.has(option.value);
	}

	// a checkbox before every row, as in frappe-ui; CSS ticks it from data-state
	mark_row(el, picked) {
		if (picked) el.setAttribute("data-state", "checked");
		const check = document.createElement("span");
		check.className = "es-combobox__check";
		check.setAttribute("aria-hidden", "true");
		check.innerHTML = icon_html("check", "", COMPONENT);
		el.prepend(check);
	}

	skeleton_check() {
		return frappe.ui.skeleton.html({ css_class: "es-combobox__check" });
	}

	// the loaded list puts its Selected label first, so the loading rows start below it too
	skeleton_label() {
		if (!this.shows_selected()) return "";
		return `<div class="es-menu__group-label px-2" aria-hidden="true">${__("Selected")}</div>`;
	}

	// tick the rows on screen without redrawing them, so nothing moves
	sync_rows() {
		for (const row of this.rows || []) {
			const picked = this.is_picked(row.option);
			row.el.setAttribute("aria-selected", picked ? "true" : "false");
			if (picked) row.el.setAttribute("data-state", "checked");
			else row.el.removeAttribute("data-state");
		}
		this.update_status();
	}

	// picked values lead the list until a search starts
	shows_selected() {
		return !this.query && this.pinned.length > 0 && this.opts.pin_selected !== false;
	}

	// without a search: Selected on top, the rest under All; a search keeps the list as it is
	view_groups(groups) {
		if (!this.shows_selected()) return groups;
		// loaded rows carry the best label and image
		const loaded = new Map(groups.flatMap((group) => group.options).map((o) => [o.value, o]));
		const selected = this.pinned.map(
			(value) => loaded.get(value) || this.picked.get(value) || to_option(value)
		);
		return [{ group: __("Selected"), options: selected }, ...this.unpinned(groups)];
	}

	render(empty_text) {
		// an Enter pressed while loading waits until the highlight has moved
		const pending_enter = this.pending_activate;
		this.pending_activate = false;
		super.render(empty_text);
		this.unlight_unseen();
		const target = this.highlighted;
		// a quick Enter on new text uses it, as a slower one would; never Create new
		const enter_target = target && (target.option || target.custom?.value_row);
		if (pending_enter && enter_target) {
			// inline, a second Enter on a picked name must not remove it
			if (!this.opts.inline || !this.is_picked(target.option)) this.activate(target);
		}
		// like an Enter on loaded rows: nothing lit and no text closes (a phone's Go)
		else if (pending_enter && !target && !this.query) this.close("owner");
	}

	// the first row to add may sit below the Selected rows: Enter must not add a row out of sight.
	// The list grows to its size after the rows come, so measure once it has.
	unlight_unseen() {
		const lit = this.highlighted;
		if (!lit || this.query || this.navigated) return;
		const growing = this.resize_animation?.playState === "running" && this.resize_animation;
		if (growing) {
			growing.finished.then(
				() => this.highlighted === lit && this.unlight_unseen(),
				() => {}
			);
			return;
		}
		if (!in_view(lit.el, this.list_el)) this.highlight(null);
	}

	// highlight the first row to add: Enter on a Selected row would remove it
	highlight_default() {
		if ((this.unlit_after_pick || this.opts.inline) && !this.query) {
			this.highlight(null);
			return;
		}
		if (!this.shows_selected()) {
			super.highlight_default();
			return;
		}
		const pinned = new Set(this.pinned);
		const target = this.rows.find((r) => !pinned.has(r.option.value) && !r.option.disabled);
		// every row already picked: nothing, so a queued Enter is dropped rather than removing one
		this.highlight(target || null, { scroll: false });
	}

	// as the list shows them: Selected first, typeahead from the first row to add
	late_pick_rows(groups) {
		const options = this.view_groups(groups)
			.flatMap((group) => group.options)
			.filter((o) => !o.disabled);
		return { options, start: options.findIndex((o) => !this.is_picked(o)) + 1 };
	}

	// a page loaded on scroll goes under All, without the values already under Selected
	append_rows(groups) {
		super.append_rows(this.shows_selected() ? this.unpinned(groups) : groups);
	}

	// the groups without the Selected values; rows with no group go under All
	unpinned(groups) {
		const pinned = new Set(this.pinned);
		return groups
			.map((group) => ({
				...group,
				group: group.group || __("All"),
				options: group.options.filter((o) => !pinned.has(o.value)),
			}))
			.filter((group) => group.options.length);
	}

	select(option) {
		const written = this.is_picked(option)
			? this.remove_value(option.value)
			: this.add_value(option);
		if (this.query && !this.opts.inline) {
			this.set_query("");
		} else if (touch_screen()) {
			this.unlit_after_pick = true;
			this.highlight(null);
		}
		this.step_from = option.value;
		// the next letter starts a new jump, not one that finds the picked row again
		this.typeahead_buffer = "";
		return written;
	}

	// custom rows with keep_open (e.g. "Use …") leave the panel open
	activate(row) {
		if (row && row.custom && row.custom.keep_open) {
			row.custom.onclick && row.custom.onclick({ query: this.query, combobox: this });
			return;
		}
		super.activate(row);
	}

	handle_keydown(e) {
		const { inline } = this.opts;
		// these leave the list, so they belong to what is around it
		if (inline && ["Escape", "Tab"].includes(e.key)) return;
		// typed text names a value already picked: Enter keeps it and clears the search
		const lit = this.highlighted && this.highlighted.option;
		const named = this.query && lit && this.is_picked(lit) && !(inline && this.navigated);
		if (e.key === "Enter" && named && !e.isComposing) {
			e.preventDefault();
			e.stopPropagation();
			if (!inline) this.set_query("");
			return;
		}
		super.handle_keydown(e);
	}
};

/**
 * Makes the trigger and wires the multi combobox in one call. The instance is on
 * `.data("es-combobox")`.
 * @param {MultiComboboxOpts} opts
 * @returns {JQuery}
 */
frappe.ui.multi_combobox = function (opts = {}) {
	return new frappe.ui.MultiCombobox(opts).$trigger;
};

export default frappe.ui.multi_combobox;
