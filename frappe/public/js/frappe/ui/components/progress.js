import { validated, safe_href } from "#desk/frappe/ui/components/utils.js";

frappe.provide("frappe.ui");

/**
 * @typedef {Object} ProgressOpts
 * @property {number} [value=0] Progress from 0 to 100.
 * @property {"sm"|"md"|"lg"|"xl"} [size="sm"] Bar thickness (2/4/8/12px).
 * @property {string} [label] Text above the bar. Rendered as text, never HTML; also becomes the bar's accessible name.
 * @property {boolean|function} [hint] Right-aligned value text. `true` shows "30%"; a function gets the value and returns the text (text only).
 * @property {boolean} [intervals=false] Segmented bar instead of a continuous fill.
 * @property {number} [interval_count=6] How many segments.
 * @property {string} [css_class] Extra classes on the root.
 */

const SIZES = ["sm", "md", "lg", "xl"];
let id_counter = 0;

/**
 * A linear progress bar — data imports, bulk actions, onboarding,
 * backups. Continuous by default; `intervals` renders discrete segments
 * (a stepper feel) instead. Call set_value() as work progresses — the
 * fill, the hint text and the aria value all follow.
 * @example
 * const progress = new frappe.ui.Progress({ label: __("Importing"), hint: true });
 * area.append(progress.$el);
 * frappe.realtime.on("import_progress", (data) => progress.set_value(data.percent));
 */
frappe.ui.Progress = class Progress {
	/** @param {ProgressOpts} opts */
	constructor(opts = {}) {
		this.opts = opts;
		this.size = validated(opts.size, SIZES, "size", "Progress") || "sm";
		this.intervals = !!opts.intervals;
		this.interval_count = opts.interval_count || 6;

		this.el = document.createElement("div");
		this.el.className = ["es-progress", opts.css_class].filter(Boolean).join(" ");

		if (opts.label || opts.hint) {
			const header = document.createElement("div");
			header.className = "es-progress__header";
			if (opts.label) {
				this.label_el = document.createElement("span");
				this.label_el.className = "es-progress__label";
				this.label_el.id = `es-progress-label-${++id_counter}`;
				this.label_el.textContent = opts.label;
				header.appendChild(this.label_el);
			}
			if (opts.hint) {
				this.hint_el = document.createElement("span");
				this.hint_el.className = "es-progress__hint";
				header.appendChild(this.hint_el);
			}
			this.el.appendChild(header);
		}

		this.track = document.createElement("div");
		this.track.className = "es-progress__track";
		this.track.setAttribute("role", "progressbar");
		this.track.setAttribute("aria-valuemin", "0");
		this.track.setAttribute("aria-valuemax", "100");
		if (this.label_el) this.track.setAttribute("aria-labelledby", this.label_el.id);
		if (this.size !== "sm") this.track.setAttribute("data-size", this.size);
		this.el.appendChild(this.track);

		if (this.intervals) {
			this.track.setAttribute("data-intervals", "");
			this.segments = [];
			for (let i = 0; i < this.interval_count; i++) {
				const segment = document.createElement("div");
				segment.className = "es-progress__segment";
				this.segments.push(segment);
				this.track.appendChild(segment);
			}
		} else {
			this.fill = document.createElement("div");
			this.fill.className = "es-progress__fill";
			this.track.appendChild(this.fill);
		}

		this.set_value(opts.value || 0);
		this.$el = $(this.el);
	}

	/** Move the bar. Values outside 0-100 are clamped for display. */
	set_value(value) {
		this.value = value;
		const shown = Math.min(Math.max(value, 0), 100);
		this.track.setAttribute("aria-valuenow", String(shown));

		if (this.intervals) {
			// how many segments count as done (all of them past 100)
			const filled = Math.round((shown / 100) * this.interval_count);
			this.segments.forEach((segment, i) => {
				segment.toggleAttribute("data-filled", i < filled);
			});
		} else {
			this.fill.style.width = `${shown}%`;
		}

		if (this.hint_el) {
			this.hint_el.textContent =
				typeof this.opts.hint === "function"
					? this.opts.hint(value)
					: `${Math.round(shown)}%`;
		}
	}

	get_value() {
		return this.value;
	}

	/** Change the label text. Only works on a bar built with a `label`. */
	set_label(label) {
		if (this.label_el) this.label_el.textContent = label;
	}
};

/**
 * Convenience form: build the bar and get the element back, so it chains
 * inside append(...) calls. The instance is on `.data("es-progress")` when
 * you need set_value.
 * @param {ProgressOpts} opts
 * @returns {JQuery}
 * @example body.append(frappe.ui.progress({ label: __("Backing up"), hint: true, value: 10 }));
 */
frappe.ui.progress = function (opts = {}) {
	const progress = new frappe.ui.Progress(opts);
	progress.$el.data("es-progress", progress);
	return progress.$el;
};

/**
 * Markup-string form for templates. Static — no set_value; render with the
 * value you have.
 * @param {ProgressOpts} [opts]
 * @returns {string}
 */
frappe.ui.progress.html = function (opts = {}) {
	return new frappe.ui.Progress(opts).el.outerHTML;
};

/**
 * @typedef {Object} StepperStep
 * @property {string} label Translated step name.
 * @property {string|Element|JQuery|((index:number)=>string|Element|JQuery)} [content] Shown beside the marker line in the vertical layout; a string shows as text. Built when the steps render: on creation and whenever the current step or a step's state changes.
 *
 * @typedef {Object} StepperOpts
 * @property {StepperStep[]} steps
 * @property {number} [current=0] Index of the active step.
 * @property {string} [label] Accessible name for the nav. Defaults to "Steps".
 * @property {(index:number)=>boolean} [is_locked] Steps that can't be jumped to yet; checked on every render.
 * @property {(index:number)=>boolean} [is_completed] Marks a step done. Without it, every step before the current one counts as done.
 * @property {(index:number)=>void} [on_step_click] Called for an unlocked step; call set_current to move.
 * @property {(index:number)=>void} [on_locked_click] Called for a locked step; ignored if not given.
 * @property {boolean} [compact] Show a progress bar with "Step x of y" instead of the steps, for narrow layouts. Horizontal only.
 * @property {(done:number, count:number)=>string} [hint] Replaces the "Step x of y" text in compact mode.
 * @property {"horizontal"|"vertical"} [orientation="horizontal"] Vertical stacks the steps, each with its content, for a checklist that stays open.
 * @property {"right"|"left"|"top"|"bottom"} [label_position="right"] Where each label sits relative to its marker. Horizontal only.
 * @property {string} [css_class] Extra classes on the nav.
 */

/**
 * Step header for multi-step flows. Styles are in espresso/components/stepper.css.
 *
 * @example
 * const stepper = new frappe.ui.Stepper({
 *   steps: [{ label: __("Config") }, { label: __("Import") }],
 *   on_step_click: (i) => stepper.set_current(i),
 * });
 * $(".wizard-head").append(stepper.$el);
 *
 * @example
 * frappe.ui.stepper({
 *   orientation: "vertical",
 *   steps: [{ label: __("Accounts"), content: $accounts_actions }, { label: __("Go Live") }],
 * });
 */
frappe.ui.Stepper = class Stepper {
	/** @param {StepperOpts} opts */
	constructor(opts = {}) {
		this.steps = opts.steps || [];
		this.current = opts.current || 0;
		this.is_locked = opts.is_locked || null;
		this.is_completed = opts.is_completed || null;
		this.on_step_click = opts.on_step_click || null;
		this.on_locked_click = opts.on_locked_click || null;
		this.vertical = opts.orientation === "vertical";
		this.compact = Boolean(opts.compact) && !this.vertical;
		this.hint = opts.hint || ((done, count) => __("Step {0} of {1}", [done, count]));

		this.nav = document.createElement("nav");
		this.nav.className = [
			"es-stepper",
			this.vertical && "es-stepper--vertical",
			opts.css_class,
		]
			.filter(Boolean)
			.join(" ");
		const label_position =
			!this.vertical && ["bottom", "top", "left"].includes(opts.label_position)
				? opts.label_position
				: "right";
		if (label_position !== "right") {
			this.nav.classList.add(`es-stepper--label-${label_position}`);
		}
		if (label_position === "bottom" || label_position === "top") {
			// Caps each label at its share of the row.
			this.nav.style.setProperty("--es-stepper-steps", this.steps.length);
		}
		this.nav.setAttribute("aria-label", opts.label || __("Steps"));

		this.$el = $(this.nav);
		this.$el.data("es-stepper", this);
		this.render();
	}

	/** Make a step active and re-render. */
	set_current(index) {
		this.current = Math.max(0, Math.min(index, this.steps.length - 1));
		this.render();
	}

	/** Move forward one step. Locks are not checked; validate before calling. */
	next_step() {
		this.set_current(this.current + 1);
	}

	/** Move back one step. */
	prev_step() {
		this.set_current(this.current - 1);
	}

	/** Re-check is_locked and is_completed without moving. */
	refresh() {
		this.render();
	}

	render() {
		// Owners re-render often, so skip the rebuild when nothing changed.
		const done = (index) =>
			this.is_completed ? Boolean(this.is_completed(index)) : index < this.current;
		const render_key = [
			this.compact ? "compact" : "full",
			this.current,
			...this.steps.map(
				(step, index) =>
					`${step.label}:${Number(done(index))}:${
						this.is_locked && index !== this.current
							? Number(Boolean(this.is_locked(index)))
							: 0
					}`
			),
		].join("|");
		if (render_key === this._render_key) return;
		this._render_key = render_key;

		// A rebuild drops focus, so restore it to the same step for keyboard users.
		const focused =
			document.activeElement && this.nav.contains(document.activeElement)
				? document.activeElement
				: null;
		const had_focus = focused
			? Array.from(this.nav.querySelectorAll(".es-stepper__step")).indexOf(
					focused.closest(".es-stepper__step")
			  )
			: -1;

		this.nav.textContent = "";

		if (this.compact) {
			this.render_compact();
			return;
		}

		// vertical steps are an ordered list, so assistive tech announces their count and order
		const list = this.vertical && document.createElement("ol");
		if (list) {
			list.className = "es-stepper__list";
			this.nav.appendChild(list);
		}

		this.steps.forEach((step, index) => {
			const step_el = this.make_step(step, index, done);
			if (list) {
				list.appendChild(this.make_item(step, index, step_el, done));
				return;
			}
			if (index > 0) {
				this.nav.appendChild(this.make_connector(done(index - 1)));
			}
			this.nav.appendChild(step_el);
		});

		// content nodes are reused, so a control inside one gets its focus back
		if (focused && this.nav.contains(focused)) {
			focused.focus({ preventScroll: true });
		} else if (had_focus > -1) {
			const target = this.nav.querySelectorAll(".es-stepper__step")[had_focus];
			target && target.focus({ preventScroll: true });
		}
	}

	make_step(step, index, done) {
		const locked = Boolean(this.is_locked && index !== this.current && this.is_locked(index));
		const is_done = done(index);
		const state =
			index === this.current ? "active" : is_done ? "completed" : locked ? "locked" : null;

		// a step nothing can click is text, so keyboard users get no dead tab stop
		const clickable = Boolean(this.on_step_click || this.on_locked_click);
		const step_el = document.createElement(clickable ? "button" : "div");
		if (clickable) step_el.type = "button";
		step_el.className = "es-stepper__step";
		if (state) step_el.setAttribute("data-state", state);
		if (state === "active") step_el.setAttribute("aria-current", "step");
		// Separate from data-state so a revisited done step can also be active.
		if (is_done) step_el.setAttribute("data-completed", "true");
		// Not `disabled`, so locked steps stay in the tab order; the click guard blocks.
		if (locked) step_el.setAttribute("aria-disabled", "true");

		const marker = document.createElement("span");
		marker.className = "es-stepper__marker";
		const icon_name = is_done
			? state === "active"
				? "dot"
				: "check"
			: state === "active"
			? "circle-dot-dashed"
			: "circle-dashed";
		marker.innerHTML = frappe.utils.icon(icon_name, "sm", "", "", "", true);
		step_el.appendChild(marker);

		const label = document.createElement("span");
		label.className = "es-stepper__label";
		label.textContent = step.label;
		step_el.appendChild(label);
		// Full label on hover, since long ones get cut off.
		step_el.title = step.label;

		if (clickable) {
			step_el.addEventListener("click", () => {
				if (step_el.getAttribute("aria-disabled") === "true") {
					this.on_locked_click && this.on_locked_click(index);
					return;
				}
				if (index === this.current) return;
				this.on_step_click && this.on_step_click(index);
			});
		}

		return step_el;
	}

	make_connector(completed) {
		const connector = document.createElement("span");
		connector.className = "es-stepper__connector";
		connector.setAttribute("aria-hidden", "true");
		if (completed) {
			connector.setAttribute("data-completed", "true");
		}
		return connector;
	}

	make_item(step, index, step_el, done) {
		const item = document.createElement("li");
		item.className = "es-stepper__item";
		item.appendChild(step_el);
		if (index < this.steps.length - 1) {
			item.appendChild(this.make_connector(done(index)));
		}
		let content = typeof step.content === "function" ? step.content(index) : step.content;
		// a string stays text, like the label beside it
		if (typeof content === "string") content = content && document.createTextNode(content);
		if (content && $(content).length) {
			const body = document.createElement("div");
			body.className = "es-stepper__content";
			$(body).append(content);
			item.appendChild(body);
		}
		return item;
	}

	render_compact() {
		const done = this.current + 1;
		const count = this.steps.length;
		$(this.nav).append(
			frappe.ui.progress({
				label: this.steps[this.current]?.label || "",
				hint: () => this.hint(done, count),
				intervals: true,
				interval_count: count,
				size: "md",
				value: count ? (done / count) * 100 : 0,
			})
		);
	}
};

/**
 * Returns the element; the instance is on `.data("es-stepper")`.
 * @param {StepperOpts} [opts]
 * @returns {JQuery}
 */
frappe.ui.stepper = (opts) => new frappe.ui.Stepper(opts).$el;

/**
 * @typedef {Object} EmptyStateAction
 * @property {string} label Button/link text. Rendered as text, never HTML.
 * @property {"solid"|"subtle"|"outline"|"ghost"} [variant] Button look (defaults: subtle for buttons, ghost for links).
 * @property {"gray"|"red"} [theme]
 * @property {string} [icon] Leading lucide icon.
 * @property {function} [onclick] Renders the action as a button (element form only).
 * @property {string} [href] Renders the action as a link (opens in a new tab). Code-running schemes are refused.
 * @property {string} [css_class] Extra classes on this action (e.g. a hook a caller wires clicks to).
 */

/**
 * @typedef {Object} EmptyStateOpts
 * @property {string} [icon] Lucide icon shown in a round grey well above the title.
 * @property {string} [title] The headline. Rendered as text, never HTML. Left out when the
 *   description says it all.
 * @property {string} [description] Smaller supporting line under the title.
 * @property {EmptyStateAction[]} [actions] One or more actions — e.g. a "New …" button plus a docs link. Rendered in a row.
 * @property {string} [css_class] Extra classes on the root (e.g. a min-height so it fills its container).
 */

const VARIANTS = ["solid", "subtle", "outline", "ghost"];

// EmptyState has no state and no data-attribute contract, so it carries NO
// component stylesheet — it's composed entirely from the shared utility
// classes (utilities.scss + typography.css) right in the markup. The styling
// mirrors frappe-ui (AccountingDesktop.vue): a round grey icon well, a
// medium title, a small muted description, then the actions.

/** One action → a button (onclick) or a link (href), styled as an es-button. */
function build_action(action) {
	if (!action || !action.label) return null;

	if (action.href) {
		// a real <a> so the docs link behaves like a link (new tab, etc.);
		// reuses the es-button look via the class (button.css is element-neutral)
		const href = safe_href(action.href, "empty_state");
		const variant =
			validated(action.variant, VARIANTS, "action variant", "empty_state") || "ghost";
		const a = document.createElement("a");
		a.className = ["es-button", action.css_class].filter(Boolean).join(" ");
		if (variant !== "subtle") a.setAttribute("data-variant", variant);
		if (action.theme === "red") a.setAttribute("data-theme", "red");
		if (href) {
			a.href = href;
			a.target = "_blank";
			a.rel = "noreferrer noopener";
		}
		if (action.icon) {
			a.insertAdjacentHTML(
				"beforeend",
				frappe.utils.icon(action.icon, "sm", "", "", "", true)
			);
		}
		const label = document.createElement("span");
		label.className = "es-button__label";
		label.textContent = action.label;
		a.appendChild(label);
		return a;
	}

	// onclick (or nothing) → a normal button
	return frappe.ui.button({
		label: action.label,
		variant: action.variant,
		theme: action.theme,
		icon: action.icon,
		icon_right: action.icon_right,
		size: action.size,
		css_class: action.css_class,
		onclick: action.onclick,
	})[0];
}

/**
 * A "nothing here yet" block for empty lists, reports, tables and pages:
 * an icon, a title, an optional description, and any number of actions
 * (a create button, a docs link, both). Styled purely with utility classes
 * — there is no empty-state stylesheet.
 * @param {EmptyStateOpts} [opts]
 * @returns {JQuery} the root element
 * @example
 * list_area.append(frappe.ui.empty_state({
 *     icon: "inbox",
 *     title: __("No invoices yet"),
 *     description: __("Create your first invoice to get started."),
 *     actions: [
 *         { label: __("New Invoice"), variant: "solid", icon: "plus", onclick: () => this.new_doc() },
 *         { label: __("Learn more"), href: "https://docs.erpnext.com/invoicing", icon: "external-link" },
 *     ],
 * }));
 */
frappe.ui.empty_state = function (opts = {}) {
	const wrap = document.createElement("div");
	// Default breathing room: the content centres in a min-height box so it
	// isn't jammed against the edges. Pass a bigger min-h-* in css_class to
	// override — utilities are ordered ascending, so a larger step wins.
	wrap.className = [
		"flex flex-col items-center justify-center text-center gap-3 min-h-48",
		opts.css_class,
	]
		.filter(Boolean)
		.join(" ");

	if (opts.icon) {
		const well = document.createElement("div");
		well.className =
			"flex size-11 items-center justify-center rounded-full bg-surface-gray-2 text-ink-gray-5";
		// icon inherits the well's ink colour via stroke="currentColor"
		well.insertAdjacentHTML("beforeend", frappe.utils.icon(opts.icon, "md", "", "", "", true));
		wrap.appendChild(well);
	}

	// title + description sit close together (their own tight gap)
	const text = document.createElement("div");
	text.className = "flex flex-col items-center gap-1";
	if (opts.title) {
		const title = document.createElement("div");
		title.className = "text-base-medium text-ink-gray-8";
		title.textContent = opts.title;
		text.appendChild(title);
	}
	if (opts.description) {
		const desc = document.createElement("div");
		desc.className = "text-p-sm text-ink-gray-5 max-w-sm";
		desc.textContent = opts.description;
		text.appendChild(desc);
	}
	wrap.appendChild(text);

	const actions = (opts.actions || []).map(build_action).filter(Boolean);
	if (actions.length) {
		const row = document.createElement("div");
		row.className = "flex flex-wrap items-center justify-center gap-2";
		actions.forEach((node) => row.appendChild(node));
		wrap.appendChild(row);
	}

	return $(wrap);
};

/**
 * Markup-string form for templates. Static — button `onclick`s can't survive
 * a string, so use `href` actions (or the element form) when you need clicks.
 * @param {EmptyStateOpts} [opts]
 * @returns {string}
 */
frappe.ui.empty_state.html = function (opts = {}) {
	return frappe.ui.empty_state(opts)[0].outerHTML;
};

export default frappe.ui.progress;
