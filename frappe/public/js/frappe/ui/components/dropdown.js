import { MenuTree } from "#desk/frappe/ui/components/menu.js";
import { SIDES, ALIGNS } from "#desk/frappe/ui/components/position.js";
import { validated, is_group } from "#desk/frappe/ui/components/utils.js";

frappe.provide("frappe.ui");

/**
 * @typedef {Object} DropdownOpts
 * @property {Element|JQuery} [trigger] An existing element that opens the menu. Omit to have one made from `button`.
 * @property {Object} [button] Options for the generated frappe.ui.button trigger (ignored when `trigger` is passed).
 * @property {Array|function} options Menu items and { group, options } sections — see MenuItem in menu.js. A function is called fresh on every open, and may return a Promise of the items — the menu opens with a loading row and fills in when it settles. Individual items can lazy-load the same way via a function `submenu`.
 * @property {"top"|"right"|"bottom"|"left"} [side="bottom"] Which side of the trigger the menu opens on.
 * @property {"start"|"center"|"end"} [align="start"] How the menu lines up along that side.
 * @property {number} [offset=4] Gap between trigger and menu, in px.
 * @property {string} [empty_text] Shown when no items are visible.
 * @property {function} [on_open]
 * @property {function} [on_close] Called with the reason: "activate" | "escape" | "outside" | "tab" | "navigate" | "owner".
 * @property {boolean} [sheet_on_mobile=false] On a phone, open the items in a frappe.ui.BottomSheet instead; `on_close` then gets the sheet's reasons.
 * @property {function} [sheet_title] Called on every sheet open; returns the sheet's title.
 * @property {function} [mobile_sheet] Called on every open on a phone. Return a function that takes the items and returns BottomSheet options (or a promise of them), to open that sheet instead; return nothing to open as usual.
 */

// TODO: switch/checkbox rows (frappe-ui DropdownSwitchOption) — needs the
// es-switch control first; goes here + menu.js when a consumer needs it.

/**
 * Action menu on a trigger button — the espresso replacement for bootstrap's
 * data-toggle="dropdown". Follows the menu-button pattern: ArrowDown/Enter/
 * Space open it (keyboard opens skip the animation and focus the first row),
 * arrows navigate, ArrowRight/Left walk submenus, typing jumps to a matching
 * row, holding Alt underlines each row's letter (Alt+letter activates it),
 * and Escape returns to the trigger.
 * @example
 * new frappe.ui.Dropdown({
 *     trigger: this.$el.find(".menu-btn"),
 *     options: [
 *         { label: __("Edit"), icon: "pen", onclick: () => this.edit() },
 *         { label: __("Delete"), icon: "trash", theme: "red", onclick: () => this.delete() },
 *     ],
 * });
 */
frappe.ui.Dropdown = class Dropdown {
	/** @param {DropdownOpts} opts */
	constructor(opts = {}) {
		this.opts = opts;
		this.options = opts.options || [];
		this.side = validated(opts.side, SIDES, "side", "Dropdown") || "bottom";
		this.align = validated(opts.align, ALIGNS, "align", "Dropdown") || "start";
		this.offset = opts.offset == null ? 4 : opts.offset;
		this.menu = null;

		const button_opts = { ...opts.button };
		// icon-only buttons need no fallback label
		if (
			!button_opts.label &&
			!button_opts.icon &&
			!button_opts.icon_left &&
			!button_opts.icon_right
		) {
			button_opts.label = __("Options");
		}
		// the trigger button owns the click that opens the menu, so its own
		// onclick would double up — drop it (the menu's action lives on the
		// item rows, not the trigger)
		if (button_opts.onclick) {
			console.warn(
				"frappe.ui.Dropdown: button.onclick is ignored — put actions on the items"
			);
			delete button_opts.onclick;
		}
		this.$trigger = opts.trigger ? $(opts.trigger) : frappe.ui.button(button_opts);
		this.trigger_el = this.$trigger[0];

		if (!this.trigger_el) {
			console.warn("frappe.ui.Dropdown: trigger element not found");
			return;
		}

		this.trigger_el.setAttribute("aria-haspopup", "menu");
		this.trigger_el.setAttribute("aria-expanded", "false");

		// a click right after a pointerdown is a mouse/touch open (animated);
		// anything else (Enter/Space) is a keyboard open (instant, per the
		// frappe-ui motion spec)
		this.last_pointerdown = 0;
		this.onpointerdown = () => (this.last_pointerdown = Date.now());
		this.onclick = (e) => {
			e.preventDefault();
			if (this.is_open) {
				this.close("owner");
			} else if (Date.now() - this.last_pointerdown < 300) {
				this.open({ motion: "animated", focus: null });
			} else {
				// no recent pointerdown means this "click" came from Enter
				// or Space on the focused trigger
				this.open({ motion: "instant", focus: "first" });
			}
		};
		// the menu-button pattern: ArrowDown opens onto the first row,
		// ArrowUp opens onto the last (Enter/Space arrive as clicks above)
		this.onkeydown = (e) => {
			if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
			e.preventDefault();
			if (!this.is_open) {
				this.open({ motion: "instant", focus: e.key === "ArrowDown" ? "first" : "last" });
			}
		};
		this.trigger_el.addEventListener("pointerdown", this.onpointerdown);
		this.trigger_el.addEventListener("click", this.onclick);
		this.trigger_el.addEventListener("keydown", this.onkeydown);
	}

	get is_open() {
		return !!this.menu || !!this.sheet;
	}

	open({ motion = "animated", focus = null } = {}) {
		if (this.is_open || !this.trigger_el) return;
		const build_sheet = frappe.is_mobile() && this.opts.mobile_sheet?.();
		if (build_sheet || (this.opts.sheet_on_mobile && frappe.is_mobile())) {
			this.open_sheet(build_sheet);
			return;
		}
		this.menu = new MenuTree({
			options: this.options,
			empty_text: this.opts.empty_text,
			component: "Dropdown",
			anchor: () => this.trigger_el.getBoundingClientRect(),
			// clicks on the trigger must not count as "clicked outside" —
			// the toggle above owns them (otherwise a click on the open
			// trigger would close the menu and instantly reopen it)
			ignore: [this.trigger_el],
			on_close: (reason) => {
				this.menu = null;
				this.trigger_el.setAttribute("aria-expanded", "false");
				// bring focus back to the trigger on every keyboard close —
				// Escape/activate land on it, and for Tab this runs before the
				// browser's own Tab, so focus moves on from the trigger (its
				// real place in the page) instead of jumping to the body-level
				// panel's neighbours. A click elsewhere already moved focus.
				if (reason === "escape" || reason === "activate" || reason === "tab") {
					this.trigger_el.focus({ preventScroll: true });
				}
				this.opts.on_close && this.opts.on_close(reason);
			},
		});
		this.menu.open({ side: this.side, align: this.align, offset: this.offset, motion, focus });
		this.trigger_el.setAttribute("aria-expanded", "true");
		this.opts.on_open && this.opts.on_open();
	}

	async open_sheet(build_sheet) {
		// holds the place while the items and the sheet's bundle load: a second tap opens
		// nothing, and a close cancels the open
		const pending = (this.sheet = { close: () => (this.sheet = null) });
		try {
			const [options] = await Promise.all([
				typeof this.options === "function" ? this.options() : this.options,
				frappe.require(["bottom_sheet.bundle.js", "bottom_sheet.bundle.css"]),
			]);
			const items = this.sheet_options(options);
			const sheet_opts = build_sheet
				? await build_sheet(items)
				: { title: this.opts.sheet_title?.(), options: items };
			if (this.sheet !== pending) return;
			this.sheet = new frappe.ui.BottomSheet({
				...sheet_opts,
				on_close: (reason) => {
					sheet_opts.on_close?.(reason);
					this.sheet = null;
					this.trigger_el.setAttribute("aria-expanded", "false");
					this.opts.on_close && this.opts.on_close(reason);
				},
			});
		} catch (error) {
			if (this.sheet === pending) this.sheet = null;
			throw error;
		}
		this.sheet.open();
		this.trigger_el.setAttribute("aria-expanded", "true");
		this.opts.on_open && this.opts.on_open();
	}

	// a phone has no keyboard for the shortcuts; and like the menu, the sheet closes after a
	// click whatever the handler returns
	sheet_options(items) {
		return (items || []).map((item) => {
			if (!item) return item;
			if (is_group(item)) return { ...item, options: this.sheet_options(item.options) };
			const submenu = Array.isArray(item.submenu)
				? this.sheet_options(item.submenu)
				: item.submenu;
			const onclick = item.onclick && ((e) => void item.onclick(e));
			return { ...item, shortcut: undefined, onclick, submenu };
		});
	}

	close(reason = "owner") {
		this.menu && this.menu.close(reason);
		this.sheet?.close(reason);
	}

	toggle() {
		this.is_open ? this.close("owner") : this.open();
	}

	/** Swap the menu contents; takes effect on the next open. */
	set_options(options) {
		this.options = options || [];
	}

	destroy() {
		this.close("owner");
		if (!this.trigger_el) return;
		this.trigger_el.removeEventListener("pointerdown", this.onpointerdown);
		this.trigger_el.removeEventListener("click", this.onclick);
		this.trigger_el.removeEventListener("keydown", this.onkeydown);
	}
};

/**
 * Convenience form: makes the trigger button and wires the dropdown in one
 * call. Returns the trigger element (append it wherever); the instance is
 * on `.data("es-dropdown")` when you need open/close/set_options.
 * @param {DropdownOpts} opts
 * @returns {JQuery}
 * @example page_actions.append(frappe.ui.dropdown({
 *     button: { label: __("Actions") },
 *     options: [{ label: __("Duplicate"), onclick: () => {} }],
 * }));
 */
frappe.ui.dropdown = function (opts = {}) {
	const dropdown = new frappe.ui.Dropdown(opts);
	dropdown.$trigger.data("es-dropdown", dropdown);
	return dropdown.$trigger;
};

// Right-clicks a menu has already answered. The event bubbles through every target it sits in,
// and only the innermost menu should open.
const claimed = new WeakSet();

/**
 * @typedef {Object} ContextMenuOpts
 * @property {Element|JQuery} target Right-clicking anywhere in this element opens the menu at the cursor.
 * @property {Array|function} options Same menu items/groups as frappe.ui.Dropdown. A function is called fresh on every open — handy for menus that depend on which row was clicked — and may return a Promise of the items (the menu opens with a loading row and fills in when it settles).
 * @property {string} [empty_text] Shown when no items are visible.
 * @property {function} [on_open] Called with the contextmenu event, before the menu renders — set per-row options here.
 * @property {function} [on_close] Called with the reason: "activate" | "escape" | "outside" | "tab" | "navigate" | "owner".
 */

/**
 * Right-click menu for a surface (a list row, a card, a canvas). Same
 * options as frappe.ui.Dropdown; the page can't scroll while it's open,
 * same as native context menus. When targets nest, the innermost menu opens. While open, the target carries
 * data-state="open" — style that to highlight the card/row being acted on.
 * @example
 * new frappe.ui.ContextMenu({
 *     target: row_el,
 *     options: () => this.get_row_actions(),
 * });
 */
frappe.ui.ContextMenu = class ContextMenu {
	/** @param {ContextMenuOpts} opts */
	constructor(opts = {}) {
		this.opts = opts;
		this.options = opts.options || [];
		this.menu = null;

		// resolve first, then check — a selector that matches nothing or an
		// empty jQuery set is truthy but has no [0], so guarding opts.target
		// alone would still crash on the addEventListener below
		this.target_el = opts.target ? $(opts.target)[0] : null;
		if (!this.target_el) {
			console.warn("frappe.ui.ContextMenu: a target element is required");
			return;
		}
		this.oncontextmenu = (e) => {
			if (claimed.has(e)) return;
			claimed.add(e);
			e.preventDefault();
			this.opts.on_open && this.opts.on_open(e);
			this.open_at(e.clientX, e.clientY);
		};
		this.target_el.addEventListener("contextmenu", this.oncontextmenu);
	}

	get is_open() {
		return !!this.menu;
	}

	/** Open at a viewport point — the contextmenu handler calls this with the cursor. */
	open_at(x, y) {
		if (!this.target_el) return;
		this.close("owner");

		// mark the surface while its menu is open — apps style this to
		// highlight the card/row being acted on (same data-state="open" a
		// radix/reka trigger gets). Whatever value was there before comes
		// back when the menu closes.
		this.previous_state = this.target_el.getAttribute("data-state");
		this.target_el.setAttribute("data-state", "open");

		// remember where focus was so a keyboard close can put it back — a
		// context menu has no trigger button to return to
		const return_focus = document.activeElement;

		// a zero-size anchor: the menu hangs off the pointer position
		const anchor = { top: y, bottom: y, left: x, right: x, width: 0, height: 0 };
		this.menu = new MenuTree({
			options: this.options,
			empty_text: this.opts.empty_text,
			component: "ContextMenu",
			anchor: () => anchor,
			lock_scroll: true,
			on_close: (reason) => {
				if (this.previous_state == null) {
					this.target_el.removeAttribute("data-state");
				} else {
					this.target_el.setAttribute("data-state", this.previous_state);
				}
				// don't leave focus stranded on the removed panel — send it
				// back where it was (Escape/activate), and for Tab this runs
				// before the browser's Tab so it continues from there
				if (
					(reason === "escape" || reason === "activate" || reason === "tab") &&
					return_focus &&
					return_focus.isConnected
				) {
					return_focus.focus({ preventScroll: true });
				}
				this.menu = null;
				this.opts.on_close && this.opts.on_close(reason);
			},
		});
		this.menu.open({ side: "bottom", align: "start", motion: "animated", focus: null });
	}

	close(reason = "owner") {
		this.menu && this.menu.close(reason);
	}

	/** Swap the menu contents; takes effect on the next open. */
	set_options(options) {
		this.options = options || [];
	}

	destroy() {
		this.close("owner");
		if (this.target_el) {
			this.target_el.removeEventListener("contextmenu", this.oncontextmenu);
		}
	}
};

export default frappe.ui.dropdown;
