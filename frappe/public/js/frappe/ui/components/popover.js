import { place, SIDES, ALIGNS } from "#desk/frappe/ui/components/position.js";
import {
	validated,
	TABBABLE,
	resolve_content,
	field_popup_open,
} from "#desk/frappe/ui/components/utils.js";

frappe.provide("frappe.ui");

/**
 * @typedef {Object} PopoverOpts
 * @property {Element|JQuery} [trigger] An existing element that opens the panel. Omit to have one made from `button`.
 * @property {Object} [button] Options for the generated frappe.ui.button trigger (ignored when `trigger` is passed).
 * @property {Element|JQuery|function|string} content The panel body. An element (or a function returning one, called fresh on every open) is the rich channel; a plain string renders as text, never HTML.
 * @property {"top"|"right"|"bottom"|"left"} [side="bottom"] Which side of the trigger the panel opens on.
 * @property {"start"|"center"|"end"} [align="start"] How the panel lines up along that side.
 * @property {number} [offset=4] Gap between trigger and panel, in px.
 * @property {string} [css_class] Extra classes on the panel (e.g. to override the default width).
 * @property {function} [on_open] Called after the panel is placed and focused.
 * @property {function} [on_close] Called with the reason: "escape" | "outside" | "tab" | "blur" | "owner".
 */

// TODO: match_trigger_width (frappe-ui's matchTargetWidth) — panel min-width
// follows the trigger; add when an autocomplete-style consumer needs it.
// frappe-ui's hover-trigger mode is deliberately not here: that's the Hover
// Card component's job.

const EXIT_MS = 100; // keep in sync with es-popover-out in popover.css

// panels other components open from inside this one (a combobox or dropdown
// menu, a datepicker) mount in <body>, so a press or focus in them is inside
const LAYERS = ".es-menu, .es-popover, .air-datepicker";
// what opened a layer: the trigger that points at it (its own search box does too)
const opener_of = (layer) =>
	layer.id &&
	[...document.querySelectorAll(`[aria-controls="${CSS.escape(layer.id)}"]`)].find(
		(el) => !layer.contains(el)
	);

let id_counter = 0;

/**
 * A small non-modal panel anchored to a trigger — real interactive content
 * (inputs, buttons) without blocking the page. Follows the radix popover
 * pattern: click toggles, focus moves into the panel on open and back to
 * the trigger on close, Escape / clicking outside / tabbing out close it.
 * The rest of the page stays live the whole time — that's the difference
 * from a dialog.
 * @example
 * new frappe.ui.Popover({
 *     trigger: this.$el.find(".filter-btn"),
 *     content: () => this.build_filter_form(),
 *     on_close: () => this.apply_filters(),
 * });
 */
frappe.ui.Popover = class Popover {
	/** @param {PopoverOpts} opts */
	constructor(opts = {}) {
		this.opts = opts;
		this.side = validated(opts.side, SIDES, "side", "Popover") || "bottom";
		this.align = validated(opts.align, ALIGNS, "align", "Popover") || "start";
		this.offset = opts.offset == null ? 4 : opts.offset;
		this.panel = null;

		// the trigger's click is the toggle, so its own onclick would double
		// up — drop it (same rule as Dropdown)
		const button_opts = { label: __("Open"), ...opts.button };
		if (button_opts.onclick) {
			console.warn(
				"frappe.ui.Popover: button.onclick is ignored — the trigger's click toggles the panel"
			);
			delete button_opts.onclick;
		}
		this.$trigger = opts.trigger ? $(opts.trigger) : frappe.ui.button(button_opts);
		this.trigger_el = this.$trigger[0];

		if (!this.trigger_el) {
			console.warn("frappe.ui.Popover: trigger element not found");
			return;
		}

		this.trigger_el.setAttribute("aria-haspopup", "dialog");
		this.trigger_el.setAttribute("aria-expanded", "false");

		this.ontriggerclick = (e) => {
			e.preventDefault();
			this.toggle();
		};
		this.trigger_el.addEventListener("click", this.ontriggerclick);
	}

	get is_open() {
		return !!this.panel;
	}

	// The panel body. Elements and element-returning functions are the rich
	// channel; strings become text nodes so they can never smuggle markup.
	resolve_content() {
		const el = resolve_content(this.opts.content, this);
		if (!el) console.warn("frappe.ui.Popover: no content to show");
		return el;
	}

	open() {
		if (this.panel || !this.trigger_el) return;
		const content = this.resolve_content();
		if (!content) return;

		const panel = document.createElement("div");
		panel.className = ["es-popover", this.opts.css_class].filter(Boolean).join(" ");
		panel.setAttribute("role", "dialog");
		// tabindex -1 so the panel itself can hold focus: keyboard users
		// arrive inside it and Tab reaches its controls next, and clicks on
		// its empty areas keep focus inside instead of dropping it on <body>
		panel.setAttribute("tabindex", "-1");
		panel.id = `es-popover-${++id_counter}`;
		panel.appendChild(content);

		// same drill as menus: into <body> first (place() needs the real
		// size), position, then data-state starts the enter animation
		document.body.appendChild(panel);
		place(panel, this.trigger_el.getBoundingClientRect(), this.side, this.align, this.offset);
		panel.setAttribute("data-state", "open");

		this.trigger_el.setAttribute("aria-expanded", "true");
		this.trigger_el.setAttribute("aria-controls", panel.id);
		this.panel = panel;

		// focus the panel, not its first control — the radix default. A
		// screen reader announces the dialog, and Tab reaches the controls;
		// auto-focusing an input would start typing-mode unannounced.
		panel.focus({ preventScroll: true });

		// Escape and Tab bookkeeping live on the panel — focus is inside it
		// (tabindex -1 keeps it there), so there's no need for a global key
		// listener that could fight other components' handlers
		// capture phase, before the field closes its own list: that Escape is the field's
		this.onkeydowncapture = (e) => {
			this.escape_for_field = e.key === "Escape" && field_popup_open(e.target);
		};
		this.onkeydown = (e) => {
			if (e.key === "Escape") {
				e.stopPropagation();
				if (this.escape_for_field) {
					// the date picker blurs its input on Escape; keep focus here for the next one
					if (!this.panel.contains(document.activeElement)) {
						this.panel.focus({ preventScroll: true });
					}
					return;
				}
				this.close("escape");
			} else if (e.key === "Tab") {
				this.handle_tab(e);
			}
		};
		// a click anywhere that isn't the panel or the trigger closes it
		// (capture: before the click can be swallowed by stopPropagation)
		this.onpointerdown = (e) => {
			if (this.is_inside(e.target)) return;
			this.close("outside");
		};
		// focus escaping the panel by any other route (programmatic, a
		// screen reader jump) also closes it — the radix "focus outside" rule
		this.onfocusin = (e) => {
			if (this.is_inside(e.target)) return;
			this.close("blur");
		};
		// the trigger can move (window resize, a scrolling container) — keep
		// the panel attached to it
		this.onreposition = () => {
			place(
				panel,
				this.trigger_el.getBoundingClientRect(),
				this.side,
				this.align,
				this.offset
			);
		};
		this.ontriggerkeydown = (e) => {
			if (e.key === "Escape") {
				e.stopPropagation();
				this.close("escape");
			}
		};
		panel.addEventListener("keydown", this.onkeydowncapture, true);
		panel.addEventListener("keydown", this.onkeydown);
		this.trigger_el.addEventListener("keydown", this.ontriggerkeydown);
		document.addEventListener("pointerdown", this.onpointerdown, { capture: true });
		document.addEventListener("focusin", this.onfocusin);
		window.addEventListener("resize", this.onreposition);
		// content that grows or shrinks while open (rows added) re-anchors too
		this.resize_observer = new ResizeObserver(this.onreposition);
		this.resize_observer.observe(panel);
		document.addEventListener("scroll", this.onreposition, { capture: true, passive: true });

		this.opts.on_open && this.opts.on_open(this);
	}

	is_inside(target) {
		if (!target || !this.panel) return false;
		if (this.panel.contains(target) || this.trigger_el.contains(target)) return true;
		const layer = target.closest && target.closest(LAYERS);
		if (!layer) return false;
		// a layer with a known opener is inside only if that opener is; another
		// component's panel (a hover card on the page) is not
		const opener = opener_of(layer);
		return opener ? this.is_inside(opener) : !layer.matches(".es-popover");
	}

	// Tab is not trapped (this is not a modal): tabbing past the panel's
	// last control closes it and puts focus back on the trigger, so the
	// browser's own Tab continues from the trigger's real place in the page
	// instead of the body-level panel's neighbours. Shift+Tab from the
	// first control mirrors that.
	handle_tab(e) {
		// Tab skips hidden controls, so the last one it can reach decides
		const tabbables = [...this.panel.querySelectorAll(TABBABLE)].filter((el) =>
			el.checkVisibility
				? el.checkVisibility({ visibilityProperty: true })
				: el.getClientRects().length > 0
		);
		const first = tabbables[0];
		const last = tabbables[tabbables.length - 1];
		const active = document.activeElement;

		if (!tabbables.length || (!e.shiftKey && active === last)) {
			this.close("tab"); // close() refocuses the trigger; Tab moves on from there
		} else if (e.shiftKey && (active === first || active === this.panel)) {
			e.preventDefault(); // land exactly on the trigger, not past it
			this.close("tab");
		}
	}

	close(reason = "owner") {
		if (!this.panel) return;
		const panel = this.panel;
		this.panel = null;

		panel.removeEventListener("keydown", this.onkeydowncapture, true);
		panel.removeEventListener("keydown", this.onkeydown);
		this.trigger_el.removeEventListener("keydown", this.ontriggerkeydown);
		document.removeEventListener("pointerdown", this.onpointerdown, { capture: true });
		document.removeEventListener("focusin", this.onfocusin);
		window.removeEventListener("resize", this.onreposition);
		this.resize_observer.disconnect();
		document.removeEventListener("scroll", this.onreposition, { capture: true });

		this.trigger_el.setAttribute("aria-expanded", "false");
		this.trigger_el.removeAttribute("aria-controls");

		// keyboard closes return focus to the trigger; a click elsewhere
		// already moved focus and shouldn't have it stolen back
		if (reason === "escape" || reason === "tab") {
			this.trigger_el.focus({ preventScroll: true });
		}

		// let the exit animation play, then drop the node
		panel.setAttribute("data-state", "closed");
		setTimeout(() => panel.remove(), EXIT_MS + 50);

		this.opts.on_close && this.opts.on_close(reason);
	}

	toggle() {
		this.is_open ? this.close("owner") : this.open();
	}

	destroy() {
		this.close("owner");
		if (!this.trigger_el) return;
		this.trigger_el.removeEventListener("click", this.ontriggerclick);
	}
};

/**
 * Convenience form: makes the trigger button and wires the popover in one
 * call. Returns the trigger element (append it wherever); the instance is
 * on `.data("es-popover")` when you need open/close.
 * @param {PopoverOpts} opts
 * @returns {JQuery}
 * @example toolbar.append(frappe.ui.popover({
 *     button: { label: __("Filter"), icon: "filter" },
 *     content: () => build_filter_form(),
 * }));
 */
frappe.ui.popover = function (opts = {}) {
	const popover = new frappe.ui.Popover(opts);
	popover.$trigger.data("es-popover", popover);
	return popover.$trigger;
};

/**
 * @typedef {Object} HoverCardOpts
 * @property {Element|JQuery|function|string} content The card body. An element (or a function returning one, called fresh on every open) is the rich channel; a plain string renders as text, never HTML.
 * @property {"top"|"right"|"bottom"|"left"} [side="bottom"] Which side of the trigger the card opens on.
 * @property {"start"|"center"|"end"} [align="center"] How the card lines up along that side.
 * @property {number} [offset=4] Gap between trigger and card, in px.
 * @property {number} [open_delay=700] Hover time before the card shows (the radix default — long enough that passing the pointer over a list of links doesn't pop cards).
 * @property {number} [close_delay=300] Grace period after the pointer leaves, so it can travel from the trigger onto the card without it vanishing.
 * @property {string} [css_class] Extra classes on the card.
 * @property {function} [on_open]
 * @property {function} [on_close]
 */

/**
 * A rich preview on hover — Tooltip's timing with Popover's body. Shows
 * after resting the pointer on the trigger, stays while the pointer is on
 * the trigger OR the card (so links inside are clickable), and goes away
 * shortly after leaving both. Escape dismisses it. Keyboard focus on the
 * trigger shows it too (immediately), blur hides it.
 *
 * It's a sighted-pointer enhancement, so the trigger gets NO aria state
 * (the radix hover-card stance): focus never moves into the card, and
 * whatever it previews must also be reachable the normal way — usually by
 * following the link it decorates.
 * @example
 * frappe.ui.hover_card(this.$el.find(".user-link"), {
 *     content: () => this.build_user_card(user),
 * });
 */
frappe.ui.HoverCard = class HoverCard {
	/**
	 * @param {Element|JQuery} trigger The element the card previews.
	 * @param {HoverCardOpts} opts
	 */
	constructor(trigger, opts = {}) {
		this.trigger_el = $(trigger)[0];
		if (!this.trigger_el) {
			console.warn("frappe.ui.HoverCard: trigger element not found");
			return;
		}

		this.opts = opts;
		this.side = validated(opts.side, SIDES, "side", "HoverCard") || "bottom";
		this.align = validated(opts.align, ALIGNS, "align", "HoverCard") || "center";
		this.offset = opts.offset == null ? 4 : opts.offset;
		this.open_delay = opts.open_delay == null ? 700 : opts.open_delay;
		this.close_delay = opts.close_delay == null ? 300 : opts.close_delay;

		this.panel = null;
		this.open_timer = null;
		this.close_timer = null;

		// hover cards are a pointer thing: a finger can't rest on a link, it
		// taps it — so touch goes straight to the link's normal behavior
		this.onenter = (e) => {
			if (e.pointerType === "touch") return;
			this.cancel_timers();
			if (!this.panel) {
				this.open_timer = setTimeout(() => this.open(), this.open_delay);
			}
		};
		this.onleave = () => {
			this.cancel_timers();
			// the grace period: long enough to travel onto the card
			if (this.panel) {
				this.close_timer = setTimeout(() => this.close(), this.close_delay);
			}
		};
		// keyboard focus shows it right away — the pointer delay exists to
		// filter accidental passes, and focusing a link is never accidental
		this.onfocus = () => {
			this.cancel_timers();
			this.open();
		};
		this.onblur = () => this.close();

		this.trigger_el.addEventListener("pointerenter", this.onenter);
		this.trigger_el.addEventListener("pointerleave", this.onleave);
		this.trigger_el.addEventListener("focus", this.onfocus);
		this.trigger_el.addEventListener("blur", this.onblur);
	}

	get is_open() {
		return !!this.panel;
	}

	cancel_timers() {
		clearTimeout(this.open_timer);
		clearTimeout(this.close_timer);
	}

	// Same policy as Popover: elements and element-returning functions are
	// the rich channel; strings become text nodes, never markup.
	resolve_content() {
		const el = resolve_content(this.opts.content, this);
		if (!el) console.warn("frappe.ui.HoverCard: no content to show");
		return el;
	}

	open() {
		if (this.panel || !this.trigger_el.isConnected) return;
		const content = this.resolve_content();
		if (!content) return;

		// the popover shell + the hover-card modifier (see hover_card.css);
		// no role, no tabindex — focus stays where it is, this is a preview
		const panel = document.createElement("div");
		panel.className = ["es-popover es-hover-card", this.opts.css_class]
			.filter(Boolean)
			.join(" ");
		panel.appendChild(content);

		document.body.appendChild(panel);
		place(panel, this.trigger_el.getBoundingClientRect(), this.side, this.align, this.offset);
		panel.setAttribute("data-state", "open");
		this.panel = panel;

		// the pointer resting on the card counts as "still there" — that's
		// what makes links inside it clickable
		panel.addEventListener("pointerenter", this.onenter);
		panel.addEventListener("pointerleave", this.onleave);

		// Escape dismisses; focus never enters the card, so listen on the
		// document (and let the event keep bubbling — unlike a popover, the
		// card holds no focus and shouldn't swallow anyone else's Escape)
		this.onkeydown = (e) => {
			if (e.key === "Escape") this.close();
		};
		this.onreposition = () => {
			place(
				panel,
				this.trigger_el.getBoundingClientRect(),
				this.side,
				this.align,
				this.offset
			);
		};
		document.addEventListener("keydown", this.onkeydown);
		window.addEventListener("resize", this.onreposition);
		document.addEventListener("scroll", this.onreposition, { capture: true, passive: true });
		// a re-render can remove the trigger under an open card; close with it
		this.observer = new MutationObserver(() => {
			if (!this.trigger_el.isConnected) this.close();
		});
		this.observer.observe(document.body, { childList: true, subtree: true });

		this.opts.on_open && this.opts.on_open(this);
	}

	close() {
		this.cancel_timers();
		if (!this.panel) return;
		const panel = this.panel;
		this.panel = null;

		this.observer.disconnect();
		document.removeEventListener("keydown", this.onkeydown);
		window.removeEventListener("resize", this.onreposition);
		document.removeEventListener("scroll", this.onreposition, { capture: true });

		// let the exit animation play, then drop the node
		panel.setAttribute("data-state", "closed");
		setTimeout(() => panel.remove(), EXIT_MS + 50);

		this.opts.on_close && this.opts.on_close();
	}

	destroy() {
		this.close();
		if (!this.trigger_el) return;
		this.trigger_el.removeEventListener("pointerenter", this.onenter);
		this.trigger_el.removeEventListener("pointerleave", this.onleave);
		this.trigger_el.removeEventListener("focus", this.onfocus);
		this.trigger_el.removeEventListener("blur", this.onblur);
	}
};

/**
 * Convenience form: attach a hover card and get the trigger back, so it
 * chains inside append(...) calls. The instance is on `.data("es-hover-card")`
 * when you need open/close/destroy.
 * @param {Element|JQuery} trigger
 * @param {HoverCardOpts} opts
 * @returns {JQuery}
 * @example list_row.append(frappe.ui.hover_card($user_link, {
 *     content: () => build_user_card(user),
 * }));
 */
frappe.ui.hover_card = function (trigger, opts = {}) {
	const card = new frappe.ui.HoverCard(trigger, opts);
	const $trigger = $(trigger);
	$trigger.data("es-hover-card", card);
	return $trigger;
};

export default frappe.ui.popover;
