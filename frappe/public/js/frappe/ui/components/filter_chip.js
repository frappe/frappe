frappe.provide("frappe.ui");

export const fill = (template, values) =>
	template.replace(/\{(\d)\}/g, (all, i) => values[i] ?? all);
export const SETTLE = { duration: 200, easing: "cubic-bezier(0.23, 1, 0.32, 1)" };
export const still = () => matchMedia("(prefers-reduced-motion: reduce)").matches;

/**
 * @typedef {Object} FilterChipOpts
 * @property {string} label Field label, translated; HTML-escaped.
 * @property {string} [icon] Lucide icon before the label.
 * @property {string} [value] Value text; empty gives a dashed chip with no remove button.
 * @property {string} [template] Sentence translated whole: {0} label, {1} value. Default "Label: value".
 * @property {Element|JQuery|function} [content] Picker under the chip; a function runs on every open.
 * @property {Object} [input] Typed box, no picker: `{ placeholder, debounce = 250, onchange(text, chip), match }`.
 * @property {function} [onremove] Called on ×; an input chip calls `input.onchange("")` instead.
 * @property {function} [onclick] For a chip with no `content`: called on click.
 * @property {function} [onpress] Called before the picker opens; return false to keep it shut.
 * @property {function} [onopen] Called after the picker opens.
 * @property {function} [onclose] Called with the chip and Popover's close reason.
 * @property {string} [popover_class] Extra classes on the picker panel.
 * @property {string} [css_class] Extra classes on the chip.
 */

const icon = (name) => frappe.utils.icon(name, "sm", "", "", "", true);
const is_touch = () => window.matchMedia("(pointer: coarse)").matches;

/** One filter as a chip. The caller owns the filter and calls `set()` when it changes. */
frappe.ui.FilterChip = class FilterChip {
	/** @param {FilterChipOpts} opts */
	constructor(opts = {}) {
		this.opts = opts;
		this.value = "";
		this.template = "";
		this.locked = false;
		this.$wrapper = $('<div class="es-filter-chip" role="group"></div>');
		if (opts.css_class) this.$wrapper.addClass(opts.css_class);
		this.$wrapper.attr("aria-label", opts.label);

		opts.input ? this.make_input() : this.make_button();

		this.$remove = $(
			`<button type="button" class="es-filter-chip__remove">${icon("x")}</button>`
		)
			.attr("aria-label", __("Remove {0} filter", [opts.label]))
			.on("click", (e) => {
				// a mouse click leaves focus where it was; a key press keeps it on the chip
				if (e.detail) e.currentTarget.blur();
				this.remove();
			})
			.appendTo(this.$wrapper);

		this.set({ value: opts.value, template: opts.template });
		this.$wrapper.data("es-filter-chip", this);
	}

	make_button() {
		this.$main = $('<button type="button" class="es-filter-chip__main"></button>').appendTo(
			this.$wrapper
		);
		const tip = (this.tip = frappe.ui
			.tooltip(this.$main, { text: "", align: "start" })
			.data("es-tooltip"));
		const set_tip = () => {
			const cut = [...this.$main[0].children].some((el) => el.scrollWidth > el.clientWidth);
			tip.set_text(this.sentence && (cut || this.more) ? this.sentence : "");
		};
		// capture phase: runs before the tooltip's own listeners
		this.$main[0].addEventListener("pointerenter", set_tip, true);
		// on the chip, so it runs before the tooltip's own focus listener on the button
		this.$wrapper[0].addEventListener("focusin", set_tip, true);
		if (this.opts.content) {
			this.make_popover();
			const popover = this.popover;
			popover.trigger_el.removeEventListener("click", popover.ontriggerclick);
			popover.trigger_el.addEventListener("click", (e) => {
				if (this.opts.onpress?.(this) === false) e.preventDefault();
				else popover.ontriggerclick(e);
			});
		} else if (this.opts.onclick) {
			this.$main.on("click", (e) => {
				this.opts.onclick(this, e);
			});
		}
	}

	make_input() {
		const input = this.opts.input;
		this.$main = $('<label class="es-filter-chip__field"></label>').appendTo(this.$wrapper);
		this.$prefix = $('<span class="es-filter-chip__label truncate"></span>');
		this.show_whole_name();
		this.$input = $(
			'<input type="text" class="es-filter-chip__input" autocomplete="off">'
		).attr({
			placeholder: input.placeholder ?? __("Search"),
			"aria-label": __("Search {0}", [this.opts.label]),
		});
		// without `for` the label would own its first control, the match button
		frappe.dom.set_unique_id(this.$input);
		this.$main.attr("for", this.$input.attr("id"));
		this.$main.append(this.$prefix, this.make_match(), this.$input);

		const changed = (this.changed = frappe.utils.debounce(() => {
			this.typing = false;
			input.onchange?.(this.$input.val().trim(), this);
		}, input.debounce ?? 250));
		this.$input.on("input", () => {
			this.typing = true;
			this.value = this.$input.val().trim();
			this.render();
			changed();
		});
		this.$input.on("keydown", (e) => {
			if (this.locked && ["Enter", " ", "ArrowDown"].includes(e.key) && this.popover) {
				e.preventDefault();
				this.popover.open();
			} else if (e.key === "Escape") {
				// a change still waiting applies now
				changed.flush();
			}
		});
		this.changed = changed;

		// a locked box opens its content (a note) on click or tap instead of taking typing
		if (this.opts.content) {
			this.make_popover();
			this.popover.trigger_el.removeEventListener("click", this.popover.ontriggerclick);
			this.$main.on("click", (e) => {
				if (!this.locked) return;
				e.preventDefault();
				if (this.opts.onpress?.(this) !== false) this.popover.toggle();
			});
		}
	}

	make_match() {
		const match = this.opts.input.match;
		if (!match) return "";
		const words = { "=": __("Equals"), like: __("Like") };
		this.$match = $('<button type="button" class="es-filter-chip__match"></button>');
		frappe.ui.dropdown({
			trigger: this.$match,
			options: () =>
				Object.entries(words).map(([condition, label]) => ({
					label,
					icon_right: condition === match.value() ? "check" : null,
					onclick: () => {
						match.onchange(condition);
						this.render();
					},
				})),
		});
		return this.$match;
	}

	// a tap on a cut-short name shows its tooltip without raising the keyboard
	show_whole_name() {
		const tip = (this.prefix_tip = frappe.ui
			.tooltip(this.$prefix, { text: this.opts.label, only_on_overflow: true })
			.data("es-tooltip"));
		this.$prefix.on("click", (e) => {
			const name = this.$prefix[0];
			if (!is_touch() || name.scrollWidth <= name.clientWidth) return;
			e.preventDefault();
			tip.show();
			setTimeout(() => tip.hide(), 2000);
		});
	}

	make_popover() {
		this.popover = new frappe.ui.Popover({
			trigger: this.$main,
			anchor: this.$wrapper,
			content: this.opts.content,
			side: "bottom",
			align: "start",
			css_class: ["es-filter-chip__panel", this.opts.popover_class]
				.filter(Boolean)
				.join(" "),
			on_open: (popover) => {
				popover.panel.setAttribute("aria-label", this.opts.label);
				this.opts.onopen?.(this);
			},
			on_close: (reason) => {
				// a typed box's label can't hold focus: return it to the box so Tab goes on from there
				if (this.$input && ["escape", "tab"].includes(reason))
					this.$input.trigger("focus");
				this.opts.onclose?.(this, reason);
			},
		});
	}

	/** `locked`: the typed box can't hold this filter, so it is read-only and a click opens `content`. */
	set({ value, template, locked, more, full } = {}) {
		if (value !== undefined) this.value = value || "";
		if (template !== undefined) this.template = template || "";
		if (more !== undefined) this.more = more || "";
		if (full !== undefined) this.full = full || "";
		if (locked !== undefined) this.locked = Boolean(locked);
		// keep what the user is typing; a change made elsewhere replaces it
		const keep =
			this.$input?.is(":focus") && (this.typing || this.$input.val().trim() === this.value);
		if (this.$input && !keep) this.$input.val(this.value);
		this.render();
	}

	render() {
		const applied = Boolean(this.value);
		this.$wrapper.attr("data-state", applied ? "applied" : "empty");
		this.$wrapper.attr("data-locked", this.locked ? "" : null);
		this.$remove.prop("hidden", !applied || (!this.opts.onremove && !this.opts.input));
		this.opts.input ? this.render_input(applied) : this.render_button(applied);
	}

	words() {
		return this.template || __("{0}: {1}");
	}

	render_button(applied) {
		const escape = frappe.utils.escape_html;
		const { label } = this.opts;
		const label_html = (text) => `<span class="es-filter-chip__label truncate">${text}</span>`;
		const parts = [this.opts.icon ? icon(this.opts.icon) : ""];
		if (applied) {
			let name = null;
			for (const piece of this.words().split(/(\{0\}|\{1\})/)) {
				const words = piece.trim();
				if (piece === "{0}") {
					name = escape(label);
					parts.push(null);
				} else if (piece === "{1}") {
					parts.push(
						`<span class="es-filter-chip__value truncate">${escape(this.value)}</span>`
					);
					if (this.more)
						parts.push(
							`<span class="es-filter-chip__more">${escape(this.more)}</span>`
						);
				} else if (
					words &&
					name !== null &&
					parts.at(-1) === null &&
					/^\p{P}+$/u.test(words)
				) {
					// keep the colon on the name's line: "Status:"
					name += escape(words);
				} else if (words) {
					parts.push(`<span class="es-filter-chip__operator">${escape(words)}</span>`);
				}
			}
			parts[parts.indexOf(null)] = label_html(name ?? "");
		} else {
			parts.push(label_html(escape(label)), icon("chevron-down"));
		}
		// redrawn only when it changed: a chip redrawn between a press and its click loses the click
		const html = parts.join("");
		if (html !== this.drawn_html) this.$main.html((this.drawn_html = html));
		this.sentence = applied ? fill(this.words(), [label, this.full || this.value]) : "";
	}

	render_input() {
		this.$prefix.text(this.opts.label);
		const match = this.opts.input.match;
		if (match) {
			const label = match.value() === "=" ? __("Equals") : __("Like");
			const drawn = match.value() === "=" ? "equal" : "equal-approximately";
			if (this.$match.attr("data-icon") !== drawn) {
				this.$match.html(icon(drawn)).attr("data-icon", drawn);
			}
			this.$match
				.prop("hidden", this.locked)
				.attr({ title: label, "aria-label": __("{0}: {1}", [this.opts.label, label]) });
		}
		this.$input
			.prop("readOnly", this.locked)
			.attr("aria-haspopup", this.locked ? "dialog" : null);
		// `size` for browsers without CSS field-sizing; it runs short for capitals, hence * 1.2
		const length = this.$input.val().length;
		this.$input.attr("size", Math.min(Math.max(Math.ceil(length * 1.2), 1), 30));
	}

	/** The chip's width with no value, measured and put back before the next paint. */
	empty_width() {
		const { value } = this;
		const typed = this.$input?.val();
		if (!value && !typed) return this.$wrapper[0].offsetWidth;
		this.value = "";
		this.$input?.val("");
		this.render();
		const width = this.$wrapper[0].offsetWidth;
		this.value = value;
		this.$input?.val(typed);
		this.render();
		return width;
	}

	remove() {
		if (this.opts.input) {
			this.changed.cancel();
			this.typing = false;
			this.close();
			this.$input.val("");
			this.value = "";
			this.render();
			this.opts.input.onchange?.("", this);
			// a phone's keyboard would come up over the list
			if (!is_touch()) this.$input.trigger("focus");
			return;
		}
		const had_focus = this.$wrapper[0].contains(document.activeElement);
		this.close();
		this.opts.onremove?.(this);
		// × hides once the chip is empty, so keep focus on the chip
		if (had_focus && this.$wrapper[0].isConnected) this.focus();
	}

	/** Not on touch screens. */
	focus() {
		if (is_touch()) return;
		(this.$input || this.$main).trigger("focus");
	}

	open() {
		this.popover?.open();
	}

	/** Hold the width so a shorter value moves nothing after it. */
	hold_width() {
		const width = this.$wrapper[0].getBoundingClientRect().width;
		if (width > parseFloat(this.$wrapper[0].style.minWidth || 0))
			this.$wrapper.css("min-width", width);
	}

	release_width() {
		const el = this.$wrapper[0];
		if (!el.style.minWidth) return;
		const from = el.getBoundingClientRect().width;
		el.style.minWidth = "";
		const to = el.getBoundingClientRect().width;
		if (Math.abs(from - to) < 1 || still()) return;
		el.animate([{ minWidth: `${from}px` }, { minWidth: `${to}px` }], SETTLE);
	}

	close() {
		this.popover?.close("owner");
	}

	destroy() {
		// a bubble showing for this chip goes with it
		this.changed?.cancel();
		this.tip?.destroy();
		this.prefix_tip?.destroy();
		this.popover?.destroy();
		this.$wrapper.remove();
	}
};

export default frappe.ui.FilterChip;
