import { validated } from "#desk/frappe/ui/components/utils.js";

frappe.provide("frappe.ui");

/**
 * @typedef {Object} TabOpts
 * @property {string} label Tab text. Rendered as text, never HTML.
 * @property {string} [icon] Lucide icon name shown before the label.
 * @property {Element|JQuery|function|string} [content] The panel body. An element (or a function returning one — called once, on first activation) is the rich channel; a plain string renders as text, never HTML.
 * @property {boolean} [disabled] Inert tab, skipped by keyboard navigation.
 */

/**
 * @typedef {Object} TabsOpts
 * @property {TabOpts[]} tabs
 * @property {number} [active=0] Index of the initially active tab.
 * @property {boolean} [vertical=false] Tab bar on the side instead of on top.
 * @property {function} [on_change] Called with (index, tab) when the active tab changes. Not called for the initial tab.
 * @property {string} [css_class] Extra classes on the root.
 */

// TODO: subtle/outline pill-look variants (Raven has them) — skipped until a
// consumer needs them; that look is Pills' job today.

let id_counter = 0;

/**
 * Underline tab bar with panels — for switching between views of the same
 * thing (a value picker wants frappe.ui.Pills instead). Follows the
 * standard tabs pattern: one tab stop for the bar, ArrowLeft/Right (Up/
 * Down when vertical) move between tabs and activate as they go, Home/End
 * jump. A tab's content function runs once, on first activation, so heavy
 * panels don't render until someone looks at them.
 * @example
 * const tabs = new frappe.ui.Tabs({
 *     tabs: [
 *         { label: __("Details"), content: () => this.render_details() },
 *         { label: __("Activity"), icon: "rotate-ccw-clock", content: () => this.render_activity() },
 *     ],
 *     on_change: (i) => this.save_last_tab(i),
 * });
 * body.append(tabs.$el);
 */
frappe.ui.Tabs = class Tabs {
	/** @param {TabsOpts} opts */
	constructor(opts = {}) {
		this.opts = opts;
		this.vertical = !!opts.vertical;
		this.active = null;

		const uid = ++id_counter;
		this.el = document.createElement("div");
		this.el.className = ["es-tabs", opts.css_class].filter(Boolean).join(" ");
		this.el.setAttribute("data-orientation", this.vertical ? "vertical" : "horizontal");

		this.list = document.createElement("div");
		this.list.className = "es-tabs__list";
		this.list.setAttribute("role", "tablist");
		this.list.setAttribute("aria-orientation", this.vertical ? "vertical" : "horizontal");
		this.el.appendChild(this.list);

		this.tabs = (opts.tabs || []).map((tab, i) => {
			const button = document.createElement("button");
			button.type = "button";
			button.className = "es-tabs__tab";
			button.id = `es-tab-${uid}-${i}`;
			button.setAttribute("role", "tab");
			if (tab.disabled) button.disabled = true;
			if (tab.icon) {
				button.insertAdjacentHTML("beforeend", frappe.utils.icon(tab.icon, "sm"));
			}
			button.appendChild(document.createTextNode(tab.label || ""));
			this.list.appendChild(button);

			const panel = document.createElement("div");
			panel.className = "es-tabs__panel";
			panel.id = `es-tabpanel-${uid}-${i}`;
			panel.setAttribute("role", "tabpanel");
			panel.setAttribute("aria-labelledby", button.id);
			// panels are in the tab order so keyboard users can get from
			// the bar into the content without hunting for a focusable
			panel.tabIndex = 0;
			button.setAttribute("aria-controls", panel.id);
			this.el.appendChild(panel);

			const entry = { tab, button, panel, rendered: false };
			button.addEventListener("click", () => this.set_active(i));
			return entry;
		});

		// the moving bar under the active tab
		this.indicator = document.createElement("span");
		this.indicator.className = "es-tabs__indicator";
		this.indicator.setAttribute("aria-hidden", "true");
		this.list.appendChild(this.indicator);

		// the tabs keyboard pattern: arrows move focus AND activate
		// (automatic activation, same as radix), wrapping and skipping
		// disabled tabs; Home/End jump to the ends
		this.list.addEventListener("keydown", (e) => {
			// horizontal arrows follow the reading direction (flip in RTL)
			const rtl = !this.vertical && frappe.utils.is_rtl();
			const forward = this.vertical ? "ArrowDown" : rtl ? "ArrowLeft" : "ArrowRight";
			const backward = this.vertical ? "ArrowUp" : rtl ? "ArrowRight" : "ArrowLeft";
			const enabled = this.tabs.filter((entry) => !entry.tab.disabled);
			if (!enabled.length) return;

			let target = null;
			if (e.key === forward || e.key === backward) {
				const step = e.key === forward ? 1 : -1;
				const current = Math.max(
					enabled.findIndex((entry) => entry === this.tabs[this.active]),
					0
				);
				target = enabled[(current + step + enabled.length) % enabled.length];
			} else if (e.key === "Home") {
				target = enabled[0];
			} else if (e.key === "End") {
				target = enabled[enabled.length - 1];
			}
			if (!target) return;
			e.preventDefault();
			this.set_active(this.tabs.indexOf(target));
			target.button.focus();
		});

		// the indicator's position depends on layout: it can't be measured
		// until the element is actually in the page, and it moves when text
		// or the container changes size. A ResizeObserver on the list
		// covers all of that (first layout after append included).
		if (window.ResizeObserver) {
			this.observer = new ResizeObserver(() => this.position_indicator());
			this.observer.observe(this.list);
		} else {
			this.onresize = () => this.position_indicator();
			window.addEventListener("resize", this.onresize);
		}

		// asked-for tab, unless it's disabled — then the first usable one
		const requested = this.tabs[opts.active || 0];
		const initial =
			requested && !requested.tab.disabled
				? requested
				: this.tabs.find((entry) => !entry.tab.disabled);
		initial && this.set_active(this.tabs.indexOf(initial), { silent: true });
		this.$el = $(this.el);
	}

	// The panel body. Elements and element-returning functions are the
	// rich channel; strings become text nodes, never markup. Functions run
	// once, on first activation.
	render_panel(entry) {
		if (entry.rendered) return;
		entry.rendered = true;
		let content = entry.tab.content;
		if (typeof content === "function") content = content(this);
		if (typeof content === "string") {
			entry.panel.textContent = content;
		} else if (content) {
			const el = $(content)[0];
			el && entry.panel.appendChild(el);
		}
	}

	set_active(index, { silent = false } = {}) {
		const entry = this.tabs[index];
		if (!entry || entry.tab.disabled || index === this.active) return;
		this.active = index;

		this.render_panel(entry);
		for (const other of this.tabs) {
			const active = other === entry;
			other.button.setAttribute("data-state", active ? "active" : "inactive");
			other.button.setAttribute("aria-selected", active ? "true" : "false");
			// one tab stop for the whole bar
			other.button.tabIndex = active ? 0 : -1;
			other.panel.setAttribute("data-state", active ? "active" : "inactive");
		}
		this.position_indicator();

		if (!silent) {
			this.opts.on_change && this.opts.on_change(index, entry.tab);
		}
	}

	get_active() {
		return this.active;
	}

	// Slide the bar under the active tab: measure where the tab sits in
	// the list and hand the numbers to CSS (which owns the animation).
	position_indicator() {
		const entry = this.tabs[this.active];
		if (!entry) return;
		const offset = this.vertical ? entry.button.offsetTop : entry.button.offsetLeft;
		const size = this.vertical ? entry.button.offsetHeight : entry.button.offsetWidth;
		if (!size) return; // not laid out yet — the observer will call again

		// the very first placement must not animate, or the bar visibly
		// slides in from the list's left edge on mount
		if (!this.indicator_placed) {
			this.indicator_placed = true;
			this.indicator.style.transition = "none";
			requestAnimationFrame(() => (this.indicator.style.transition = ""));
		}
		this.indicator.style.setProperty("--es-tabs-indicator-x", `${offset}px`);
		this.indicator.style.setProperty("--es-tabs-indicator-w", `${size}px`);
	}

	destroy() {
		this.observer && this.observer.disconnect();
		this.onresize && window.removeEventListener("resize", this.onresize);
		this.el.remove();
	}
};

/**
 * Convenience form: build the tabs and get the root element back, so it
 * chains inside append(...) calls. The instance is on `.data("es-tabs")`
 * when you need set_active/get_active.
 * @param {TabsOpts} opts
 * @returns {JQuery}
 * @example body.append(frappe.ui.tabs({ tabs: [...] }));
 */
frappe.ui.tabs = function (opts = {}) {
	const tabs = new frappe.ui.Tabs(opts);
	tabs.$el.data("es-tabs", tabs);
	return tabs.$el;
};

/**
 * @typedef {Object} TabButtonOption
 * @property {string} [label] Button text. Rendered as text, never HTML. With `icon` set, the label becomes the accessible name only.
 * @property {*} [value] What get_value()/on_change report. Defaults to the label.
 * @property {string} [icon] Icon-only button (square); pass `label` too so it has a name.
 * @property {string} [icon_left] Leading accent icon next to a visible label.
 * @property {string} [icon_right] Trailing accent icon next to a visible label.
 * @property {boolean} [active] Fallback selection when no option matches `value`.
 * @property {boolean} [disabled]
 * @property {string} [title] Native tooltip.
 * @property {function} [onclick] Called with the click event, alongside the selection change.
 * @property {Element|JQuery|function} [prefix] Rich content before the icon/label — element or fn(option) returning one. Keep it non-interactive: it sits INSIDE a radio button, and nested focusables confuse keyboards and screen readers.
 * @property {Element|JQuery|function} [suffix] Rich content after the label (a count badge, say) — element or fn(option) returning one. Same rule: non-interactive only.
 * @property {string} [css_class] Extra classes on this button.
 */

/**
 * @typedef {Object} TabButtonsOpts
 * @property {TabButtonOption[]} options The choices.
 * @property {string} [label] Accessible name for the group ("Page size", "View") — screen readers announce it when focus enters. Not visible.
 * @property {*} [value] Initially selected value. Falls back to the option marked `active`, then the first enabled one.
 * @property {"subtle"|"ghost"|"underline"|"browser-tab"} [type="subtle"] subtle = gray rail with a raised pill; ghost = no rail, tinted pill; underline = looks like tabs; browser-tab = browser-style tabs on a rail.
 * @property {"sm"|"md"} [size="sm"]
 * @property {boolean} [vertical=false]
 * @property {"left"|"right"} [direction="left"] Which edge vertical browser-tabs attach to.
 * @property {function} [on_change] Called with (value, option) when the selection changes. Not called for the initial value.
 * @property {string} [css_class] Extra classes on the group.
 */

const TYPES = ["subtle", "ghost", "underline", "browser-tab"];
const SIZES = ["sm", "md"];
const DIRECTIONS = ["left", "right"];

/**
 * A segmented single-select — a group of pills where exactly one is
 * pressed (frappe-ui's TabButtons; the unitary piece is the Pill,
 * es-pill). For choices, not navigation: page-size selectors, calendar
 * day/week/month, view toggles. Works like a radio group: click selects,
 * and with focus inside, arrow keys move the selection (wrapping,
 * skipping disabled buttons).
 * @example
 * const period = new frappe.ui.TabButtons({
 *     options: [{ label: __("Day") }, { label: __("Week") }, { label: __("Month") }],
 *     value: __("Week"),
 *     on_change: (value) => this.set_period(value),
 * });
 * toolbar.append(period.$el);
 */
frappe.ui.TabButtons = class TabButtons {
	/** @param {TabButtonsOpts} opts */
	constructor(opts = {}) {
		this.opts = opts;
		this.options = opts.options || [];
		this.type = validated(opts.type, TYPES, "type", "TabButtons") || "subtle";
		this.size = validated(opts.size, SIZES, "size", "TabButtons") || "sm";
		this.direction =
			validated(opts.direction, DIRECTIONS, "direction", "TabButtons") || "left";
		this.vertical = !!opts.vertical;

		this.el = document.createElement("div");
		this.el.className = ["es-tab-buttons", opts.css_class].filter(Boolean).join(" ");
		this.el.setAttribute("role", "radiogroup");
		// a radio group without a name is announced as just "radio group"
		if (opts.label) this.el.setAttribute("aria-label", opts.label);
		if (this.type !== "subtle") this.el.setAttribute("data-type", this.type);
		if (this.size !== "sm") this.el.setAttribute("data-size", this.size);
		if (this.vertical) {
			this.el.setAttribute("data-orientation", "vertical");
			if (this.type === "browser-tab" && this.direction === "right") {
				this.el.setAttribute("data-direction", "right");
			}
		}

		this.pills = this.options.map((option) => this.build_pill(option));
		this.pills.forEach((pill) => this.el.appendChild(pill.el));

		// initial selection: the given value, else the option marked
		// active, else the first enabled one; silent — on_change is only
		// for the user changing it
		const initial =
			("value" in opts ? this.find_by_value(opts.value) : null) ||
			this.pills.find((pill) => pill.option.active && !pill.option.disabled) ||
			this.pills.find((pill) => !pill.option.disabled);
		this.select(initial, { silent: true });

		// the radio-group keyboard pattern: one tab stop for the whole
		// group, arrows move AND select (wrapping, skipping disabled).
		// Left/Right follow the reading direction, so they flip in RTL.
		this.el.addEventListener("keydown", (e) => {
			const rtl = frappe.utils.is_rtl();
			const forward = rtl ? "ArrowLeft" : "ArrowRight";
			const backward = rtl ? "ArrowRight" : "ArrowLeft";
			const step =
				e.key === forward || e.key === "ArrowDown"
					? 1
					: e.key === backward || e.key === "ArrowUp"
					? -1
					: 0;
			if (!step) return;
			e.preventDefault();
			const enabled = this.pills.filter((pill) => !pill.option.disabled);
			if (!enabled.length) return;
			const current = Math.max(enabled.indexOf(this.selected), 0);
			const next = enabled[(current + step + enabled.length) % enabled.length];
			this.select(next);
			next.el.focus();
		});

		this.$el = $(this.el);
	}

	// Rich channel for prefix/suffix: an element or a function returning
	// one — same policy as everywhere else, never an HTML string.
	resolve_extra(extra, option) {
		if (typeof extra === "function") extra = extra(option);
		return (extra && $(extra)[0]) || null;
	}

	build_pill(option) {
		// always a real button: this is a radio choice, and a radio that
		// navigates somewhere is two controls pretending to be one
		// (frappe-ui's href/route form deliberately not ported)
		const el = document.createElement("button");
		el.type = "button";
		if (option.disabled) el.disabled = true;
		el.className = ["es-pill", option.css_class].filter(Boolean).join(" ");
		el.setAttribute("role", "radio");
		// the pill reads its own look off these (see tab_buttons.css)
		if (this.type === "underline") el.setAttribute("data-variant", "underline");
		if (this.type === "browser-tab") {
			el.setAttribute("data-variant", "browser-tab");
			// horizontal tabs always sit on the rail; vertical ones only
			// take the edge shape while selected (set in select())
			if (!this.vertical) el.setAttribute("data-tab-base", "default");
		}
		if (this.type === "ghost") el.setAttribute("data-active-style", "subtle");
		if (this.size !== "sm") el.setAttribute("data-size", this.size);

		const prefix = this.resolve_extra(option.prefix, option);
		prefix && el.appendChild(prefix);

		const main_icon = option.icon || option.icon_left;
		if (main_icon) {
			el.insertAdjacentHTML("beforeend", frappe.utils.icon(main_icon, "sm"));
		}
		if (option.icon) {
			// icon-only: square shape, the label becomes the accessible name
			el.setAttribute("data-icon-only", "");
			if (option.label) el.setAttribute("aria-label", option.label);
		} else if (option.label) {
			el.appendChild(document.createTextNode(option.label));
		}
		if (option.icon_right && !option.icon) {
			el.insertAdjacentHTML("beforeend", frappe.utils.icon(option.icon_right, "sm"));
		}

		const suffix = this.resolve_extra(option.suffix, option);
		suffix && el.appendChild(suffix);

		if (option.title) el.title = option.title;
		if (option.icon && !option.label && !option.title) {
			console.warn(
				`frappe.ui.TabButtons: icon-only button ("${option.icon}") needs a label or title`
			);
		}

		const pill = { el, option };
		el.addEventListener("click", (e) => {
			this.select(pill);
			option.onclick && option.onclick(e);
		});
		return pill;
	}

	find_by_value(value) {
		return this.pills.find((pill) => Object.is(this.value_of(pill), value));
	}

	value_of(pill) {
		return "value" in pill.option ? pill.option.value : pill.option.label;
	}

	select(pill, { silent = false } = {}) {
		if (!pill || pill === this.selected) return;
		this.selected = pill;
		for (const entry of this.pills) {
			const active = entry === pill;
			// data-state active|inactive is the Pill contract
			entry.el.setAttribute("data-state", active ? "active" : "inactive");
			entry.el.setAttribute("aria-checked", active ? "true" : "false");
			// one tab stop: only the selected button is tabbable
			entry.el.tabIndex = active ? 0 : -1;
			// vertical browser-tabs only wear the attached-edge shape while
			// selected (frappe-ui's browserTabBase behavior)
			if (this.type === "browser-tab" && this.vertical) {
				if (active) {
					entry.el.setAttribute("data-tab-base", this.direction);
				} else {
					entry.el.removeAttribute("data-tab-base");
				}
			}
		}
		if (!silent) {
			this.opts.on_change && this.opts.on_change(this.value_of(pill), pill.option);
		}
	}

	get_value() {
		return this.selected ? this.value_of(this.selected) : null;
	}

	/** Change the selection from code. Fires on_change (pass silent to not). */
	set_value(value, { silent = false } = {}) {
		const pill = this.find_by_value(value);
		if (!pill) {
			console.warn(`frappe.ui.TabButtons: no option with value "${value}"`);
			return;
		}
		this.select(pill, { silent });
	}
};

/**
 * Convenience form: build the group and get the container element back, so
 * it chains inside append(...) calls. The instance is on
 * `.data("es-tab-buttons")` when you need get_value/set_value.
 * @param {TabButtonsOpts} opts
 * @returns {JQuery}
 * @example toolbar.append(frappe.ui.tab_buttons({
 *     options: [{ label: "20" }, { label: "100" }, { label: "500" }],
 *     on_change: (value) => this.set_page_length(value),
 * }));
 */
frappe.ui.tab_buttons = function (opts = {}) {
	const tab_buttons = new frappe.ui.TabButtons(opts);
	tab_buttons.$el.data("es-tab-buttons", tab_buttons);
	return tab_buttons.$el;
};

export default frappe.ui.tabs;
