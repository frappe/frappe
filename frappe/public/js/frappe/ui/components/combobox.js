import { place, fixed_origin, visible_area } from "./position.js";
import { is_thenable, is_group, icon_html, touch_screen } from "./utils.js";
import { normalize_options as normalize_menu_options } from "./menu.js";

frappe.provide("frappe.ui");

/**
 * @typedef {Object} ComboboxOption
 * @property {string} label Row text, never HTML.
 * @property {string} value Returned by get_value().
 * @property {string} [description] Muted second line.
 * @property {string} [icon] Lucide icon name.
 * @property {string} [image] Avatar image URL.
 * @property {boolean} [avatar] Initial-letter avatar without an image.
 * @property {string} [avatar_label] Name for the avatar's letter, when not the label.
 * @property {{label: string, theme?: string}} [badge] Badge after the label.
 * @property {boolean} [disabled] Inert row.
 */

/**
 * @typedef {Object} ComboboxGroup
 * @property {string} group Section heading.
 * @property {ComboboxOption[]} options Rows in the section.
 */

/**
 * @typedef {Object} ComboboxCustomOption
 * @property {"custom"} type
 * @property {string|function} label Row text, or a function of { query }.
 * @property {string} [icon] Lucide icon name.
 * @property {function} onclick Called with { query, combobox }; closes the panel, unless `keep_open`.
 * @property {boolean} [keep_open] Keep the panel open after the click (MultiCombobox).
 * @property {boolean} [value_row] The row picks a value (e.g. "Use …"), so it is highlighted when no row matches.
 * @property {function} [condition] Called with { query }; false hides the row.
 */

/**
 * @typedef {Object} ComboboxOpts
 * @property {Array|function} options Rows, or a function of (query, { start }) returning rows, a Promise, or { rows, has_more }.
 * @property {number} [page_size] Rows per page for a function `options`.
 * @property {string} [value] Initial value.
 * @property {string} [placeholder="Select"] Trigger text when empty.
 * @property {string} [search_placeholder="Search..."] Placeholder while searching: the field's with `value_input`, else the search row's.
 * @property {string} [label] Names the field and its list for screen readers. Change it with set_label().
 * @property {boolean} [filterable=true] Filter rows on the client.
 * @property {boolean} [hide_search=false] No search; typing jumps to a row. Change it with set_hide_search().
 * @property {boolean|function} [clear_button=true] Show the × button; a function is asked each time.
 * @property {boolean|function} [tab_selects=true] Tab after typing (or moving to a row) picks it; off, Tab only closes. A function is asked at Tab time with {navigated, query}.
 * @property {boolean} [disabled=false]
 * @property {string[]|string|function} [filters] Filter chips under the list.
 * @property {ComboboxCustomOption[]} [footer] Custom rows under the list.
 * @property {boolean} [chevron=true] Show the trigger chevron.
 * @property {boolean} [value_input=false] Render the value as an <input> (`input_el`) that is also the search box.
 * @property {boolean} [panel_search=false] With `value_input`: search in a box at the top of the list; the field only shows the value.
 * @property {boolean} [open_on_focus=false] With `value_input`: focus from the keyboard or a press opens the panel; focus from code doesn't.
 * @property {function} [press_area] Returns the element where a press counts as a press on the field (its control or grid row), for `open_on_focus`.
 * @property {boolean} [arrow_keys_open=true] Arrow keys open the closed trigger.
 * @property {Array<{icon: string, title: string, href?: string, css_class?: string, onclick?: function, shortcut?: "ctrl+enter"}>} [actions] Extra trigger buttons (`action_els`).
 * @property {function} [before_open] Called with the instance before the panel is built; return false to keep it closed.
 * @property {function} [notice] Called with the instance after before_open; a message to show in the list instead of rows (nothing to search yet), or nothing. Asked again before each load while it shows.
 * @property {function} [on_change] Called with (value, option); may return a promise for the field's write, which Ctrl+S waits for.
 * @property {function} [on_reselect] Called with the option when the current value is picked again.
 * @property {function} [on_open]
 * @property {function} [on_render] Called with the instance after each draw and each loaded page, also one without new rows.
 * @property {function} [on_close] Called with the reason: "select" | "escape" | "outside" | "tab" | "owner" (a click on the trigger, a host's close) | "disabled" | "hidden". An Enter still waiting for rows sends "select" at once, and the real reason again if its pick finds no row. May return a promise that Ctrl+S waits for.
 * @property {function} [target] Returns what the field edits (its document); a pick that waits for rows after the close is dropped when this changes.
 * @property {function} [loading_shape] Returns { avatar, description }: the shape of the rows a load will bring, for the placeholder rows.
 */

const EXIT_MS = 140; // keep in sync with es-menu-out in menu.css
const DEBOUNCE_MS = 300;
const RESIZE_MS = 150;
const PANEL_OFFSET = 4;
// grid cells can be very narrow, so keep the panel at least this wide
const MIN_PANEL_WIDTH = 240;
const MIN_PANEL_HEIGHT = 160; // below this the panel may overlap the trigger
const NARROW_PANEL_WIDTH = 320; // below this the filter band drops its label
const VIEWPORT_PAD = 8;
const LOAD_MORE_THRESHOLD = 48;
// stop paging after this many pages in a row bring no new rows
const MAX_EMPTY_PAGES = 3;
// focus within this time after a mouse press came from the mouse
const POINTER_FOCUS_MS = 200;
// a click within this time after a press is a mouse click, not a keyboard one
const CLICK_AFTER_PRESS_MS = 300;
let last_pointerdown_at = 0;
let last_pointerdown_target = null;
let last_keydown_at = 0;
let last_keydown_key = "";
let last_keydown_target = null;
// a finger opened it: focusing a text box would raise the phone's keyboard
let last_press_touch = false;
// one listener per page for every combobox; record both press and click so a long press still counts
for (const type of ["pointerdown", "click"]) {
	document.addEventListener(
		type,
		(e) => {
			if (type === "pointerdown") last_press_touch = e.pointerType === "touch";
			// ignore presses inside the panel
			if (e.target.closest && e.target.closest(".es-combobox__panel")) return;
			last_pointerdown_at = Date.now();
			last_pointerdown_target = e.target;
		},
		{ capture: true, passive: true }
	);
}
// after a key press, the next focus is from the keyboard
document.addEventListener(
	"keydown",
	(e) => {
		last_pointerdown_at = 0;
		last_keydown_at = Date.now();
		last_keydown_key = e.key;
		last_keydown_target = e.target;
		last_press_touch = false;
	},
	{ capture: true, passive: true }
);

// the sticky page header covers the page below it; a dialog or the sidebar drawer sits above it
function visible_top(el, area) {
	if (el.closest(".modal, .overlay-sidebar.opened")) return area.top;
	const head = el.closest(".page-container")?.querySelector(".page-head");
	return head ? Math.max(area.top, head.getBoundingClientRect().bottom) : area.top;
}
const COMPONENT = "Combobox";

let id_counter = 0;

function is_custom(entry) {
	return entry && typeof entry === "object" && entry.type === "custom";
}

function normalize_option(entry) {
	if (entry == null) return null;
	if (typeof entry !== "object") {
		const text = String(entry);
		return { label: text, value: text };
	}
	const value = entry.value == null ? entry.label : entry.value;
	return { ...entry, label: entry.label == null ? String(value) : String(entry.label), value };
}

// custom rows are not filtered
function normalize_options(options) {
	const entries = (options || []).filter((entry) => entry != null);
	const rows = entries
		.filter((entry) => !is_custom(entry))
		.map((entry) =>
			is_group(entry)
				? { ...entry, options: entry.options.map(normalize_option).filter(Boolean) }
				: normalize_option(entry)
		);
	return { groups: normalize_menu_options(rows), custom: entries.filter(is_custom) };
}

function merge_normalized(base, extra) {
	const seen = new Set(base.groups.flatMap((group) => group.options.map((o) => o.value)));
	const added = [];
	for (const group of extra.groups) {
		const options = group.options.filter((o) => !seen.has(o.value));
		if (!options.length) continue;
		options.forEach((o) => seen.add(o.value));
		added.push({ ...group, options });
		const last = base.groups[base.groups.length - 1];
		const target = group.group
			? base.groups.find((g) => g.group === group.group)
			: last && !last.group && last;
		if (target) target.options.push(...options);
		else base.groups.push({ ...group, options });
	}
	base.custom.push(...extra.custom);
	return added;
}

function unpack(value) {
	if (value && !Array.isArray(value) && typeof value === "object" && "rows" in value) {
		return { rows: value.rows || [], has_more: value.has_more };
	}
	return { rows: value || [], has_more: undefined };
}

function find_in(groups, value) {
	for (const group of groups) {
		const hit = group.options.find((o) => o.value === value);
		if (hit) return hit;
	}
	return null;
}

function matches(option, query) {
	if (!query) return true;
	const q = query.toLowerCase();
	return [option.label, option.description, option.value].some(
		(text) => text != null && String(text).toLowerCase().includes(q)
	);
}

function prefix_html(option, size) {
	if (option.image || option.avatar) {
		return frappe.ui.avatar.html({
			image: option.image,
			label: option.avatar_label || option.label,
			size,
			theme: "shade",
		});
	}
	if (option.icon) return icon_html(option.icon, "", COMPONENT);
	return "";
}

// the first row from `start` (wrapping round) whose label starts with `text`
function typeahead_match(rows, label_of, text, start = 0) {
	const wanted = text.toLowerCase();
	for (let i = 0; i < rows.length; i++) {
		const row = rows[(start + i) % rows.length];
		if (label_of(row).toLowerCase().startsWith(wanted)) return row;
	}
	return null;
}

function needs_icon_space(options) {
	return options.some((o) => o.icon || o.image || o.avatar);
}

function has_description(groups) {
	return groups.some((group) => group.options.some((o) => o.description));
}

// a row with a subtitle is taller, so its avatar is too
function avatar_size(described) {
	return described ? "lg" : "md";
}

/**
 * Pick one value from a searchable list: a trigger plus an .es-menu panel.
 * @example
 * new frappe.ui.Combobox({
 *     options: ["Open", "Working", "Closed"],
 *     on_change: (value) => this.set_status(value),
 * });
 */
frappe.ui.Combobox = class Combobox {
	/** @param {ComboboxOpts} opts */
	constructor(opts = {}) {
		this.opts = opts;
		this.filterable = opts.filterable !== false;
		this.options = opts.options || [];
		this.value = opts.value == null ? null : opts.value;
		this.selected = this.value == null ? null : this.find_option(this.value);
		this.normalized = null; // { groups, custom }
		this.next_start = 0;
		this.has_more = false;
		this.query = "";
		this.panel = null;
		this.rows = [];
		this.footer_rows = [];
		this.request_id = 0;
		this.settled_request_id = 0; // the request whose rows are on screen
		this.id = `es-combobox-${++id_counter}`;

		this.make_trigger();
		// so scripts and tests can get the instance from the element
		this.$trigger.data("es-combobox", this);
		this.set_display();
	}

	// ---- trigger ----

	make_trigger() {
		this.trigger_el = document.createElement("div");
		this.trigger_el.className =
			"es-combobox w-full flex items-center gap-2 ps-2 pe-2 cursor-pointer text-ink-gray-8";
		this.$trigger = $(this.trigger_el);
		const t = this.trigger_el;

		this.prefix_el = document.createElement("span");
		this.prefix_el.className = "inline-flex shrink-0 text-ink-gray-6";
		this.prefix_el.hidden = true;

		if (this.opts.value_input) {
			// not readonly: paste, IME and phone keyboards never reach a readonly input; in Select mode edits are blocked in beforeinput
			this.value_el = document.createElement("input");
			this.value_el.type = "text";
			this.value_el.setAttribute("autocomplete", "off");
			this.value_el.setAttribute("spellcheck", "false");
			this.value_el.addEventListener("beforeinput", (e) => this.on_value_input(e));
			this.value_el.addEventListener("input", (e) => {
				// IME text can't be blocked: a hidden list puts the search text back
				if (this.hidden_off_screen) {
					if (!e.isComposing) this.restore_field_text();
					return;
				}
				// Android keyboards compose whole words: filter on each letter
				if (this.types_in_field) {
					this.on_typed(this.value_el.value);
					return;
				}
				// Firefox adds the IME text after compositionend
				if (e.inputType === "insertCompositionText" && !e.isComposing) this.set_display();
			});
			this.value_el.addEventListener("compositionend", (e) => {
				if (this.hidden_off_screen) {
					this.restore_field_text();
					return;
				}
				if (this.types_in_field) {
					this.on_typed(this.value_el.value);
					return;
				}
				this.set_display();
				const query = (e.data || "").split("\n")[0].trim();
				if (query && !this.disabled && !this.is_open)
					this.open({ motion: "instant", query });
			});
			// the field sets its value from picks; a change from typed text must not reach it
			this.value_el.addEventListener("change", (e) => e.stopImmediatePropagation());
			if (this.opts.open_on_focus) {
				this.value_el.addEventListener("focus", () => {
					// skip mouse focus and focus given back on close
					if (this.pointer_active || this.returning_focus || this.disabled) return;
					if (this.is_open) return;
					// a press in press_area, or Tab into an empty field; not focus from code
					const host = this.opts.press_area ? this.opts.press_area() : this.trigger_el;
					const by_pointer =
						Date.now() - last_pointerdown_at < POINTER_FOCUS_MS &&
						!!host &&
						host.contains(last_pointerdown_target);
					// not the Esc or Enter that closed a dialog and gave focus back
					const closed_dialog =
						["Escape", "Enter"].includes(last_keydown_key) &&
						(!last_keydown_target?.isConnected ||
							!!last_keydown_target.closest(".modal:not(.show)"));
					const by_key =
						Date.now() - last_keydown_at < POINTER_FOCUS_MS && !closed_dialog;
					if (!by_pointer && (!by_key || this.value != null)) return;
					this.open({ motion: "instant" });
				});
			}
			this.input_el = this.value_el;
		} else {
			this.value_el = document.createElement("span");
		}
		this.value_el.className =
			"es-combobox__value flex-1 min-w-0 truncate border-0 cursor-pointer";
		this.aria_el = this.input_el || t;
		this.aria_el.setAttribute("role", "combobox");
		this.aria_el.setAttribute("aria-haspopup", "listbox");
		this.aria_el.setAttribute("aria-expanded", "false");
		this.set_label(this.opts.label);

		this.actions_el = document.createElement("span");
		this.actions_el.className = "es-combobox__actions flex items-center gap-0.5 shrink-0";
		if (this.opts.clear_button !== false) {
			this.clear_btn = frappe.ui.button({
				icon: "x",
				variant: "ghost",
				size: "xs",
				title: __("Clear"),
				attrs: { "data-role": "clear", tabindex: "-1" },
				// applies at once; Backspace clears and opens the list to type a new value
				onclick: (e) => {
					e.stopPropagation();
					this.set_value(null, { silent: false });
					// focus stays on the field without opening its list
					this.returning_focus = true;
					this.focus();
					this.returning_focus = false;
				},
			})[0];
		}
		this.action_els = (this.opts.actions || []).map((action) => this.make_action(action));
		for (const el of [this.clear_btn, ...this.action_els].filter(Boolean)) {
			// don't count this press as a press on the field
			el.addEventListener("pointerdown", (e) => e.stopPropagation());
			this.actions_el.appendChild(el);
		}

		t.append(this.prefix_el, this.value_el);
		if (this.input_el) {
			this.spinner = document.createElement("span");
			this.spinner.className = "es-spinner shrink-0";
			this.spinner.setAttribute("aria-hidden", "true");
			this.spinner.hidden = true;
			t.append(this.spinner);
		}
		t.append(this.actions_el);
		t.insertAdjacentHTML(
			"beforeend",
			icon_html("chevron-down", "es-combobox__chevron shrink-0 text-ink-gray-4", COMPONENT)
		);
		this.chevron_el = t.querySelector(".es-combobox__chevron");
		this.set_chevron(this.opts.chevron !== false);

		this.set_disabled(!!this.opts.disabled);
		this.set_hide_search(this.opts.hide_search);

		this.last_pointerdown = 0;
		this.onpointerdown = () => {
			this.last_pointerdown = Date.now();
			// don't open on this focus; the click decides
			this.pointer_active = true;
			clearTimeout(this.pointer_timer);
			this.pointer_timer = setTimeout(() => (this.pointer_active = false), POINTER_FOCUS_MS);
		};
		// a press beside the text must not take focus from it
		this.onmousedown = (e) => {
			if (this.input_el && e.target !== this.input_el) e.preventDefault();
		};
		this.onclick = (e) => {
			// an action link routes through the desk's link handler on body
			if (this.actions_el.contains(e.target)) return;
			e.preventDefault();
			if (this.disabled) {
				this.pointer_active = false;
				return;
			}
			// on a slow tap the focus below opens it first
			const was_open = this.is_open;
			if (this.input_el && document.activeElement !== this.input_el) {
				this.input_el.focus({ preventScroll: true });
			}
			this.pointer_active = false;
			if (!was_open) {
				this.open({
					motion:
						Date.now() - this.last_pointerdown < CLICK_AFTER_PRESS_MS
							? "animated"
							: "instant",
				});
			} else if (!this.types_in_field || e.target.closest(".es-combobox__chevron")) {
				this.close("owner");
			}
		};
		this.onkeydown = (e) => {
			if (this.disabled || e.isComposing || e.keyCode === 229) return;
			if (this.run_shortcut(e)) return;
			if (this.is_open && this.block_unseen_key(e)) return;
			if (this.is_open && this.input_el) {
				this.handle_keydown(e);
				return;
			}
			if (this.is_open) {
				// field has focus while open: send arrow keys to the panel
				if (e.key === "ArrowDown" || e.key === "ArrowUp" || e.key === "Enter") {
					e.preventDefault();
					(this.input || this.panel).focus({ preventScroll: true });
					if (e.key !== "Enter") this.step(e.key === "ArrowDown" ? 1 : -1);
				} else if (e.key === "Escape") {
					e.preventDefault();
					e.stopPropagation();
					this.close("escape");
				} else if (e.key === "Tab") {
					this.close("tab");
				}
				return;
			}
			const arrow = e.key === "ArrowDown" || e.key === "ArrowUp";
			if (arrow && this.opts.arrow_keys_open === false) return; // left to the host
			if (this.types_in_field && !arrow && e.key !== "Enter") return;
			if (e.key === "Backspace" || e.key === "Delete") {
				// value is selected after Tab; Backspace/Delete clears it
				if (this.value == null) return;
				e.preventDefault();
				this.clear();
			} else if (e.key === "Enter" && this.value != null) {
				// let Enter reach the dialog's primary action
				return;
			} else if (e.key === "Enter" || e.key === " " || arrow) {
				e.preventDefault();
				this.open({ motion: "instant" });
			} else if (e.key.length === 1 && !e.ctrlKey && !e.metaKey && !e.altKey) {
				// typing on a focused field opens the panel with that character
				e.preventDefault();
				this.open({ motion: "instant", query: e.key });
			}
		};
		// stop here so the grid's arrow key handlers don't get it
		this.onaltarrow = (e) => {
			if (!e.altKey || e.shiftKey || e.ctrlKey || e.metaKey) return;
			if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
			if (this.disabled || this.is_open) return;
			e.preventDefault();
			e.stopPropagation();
			this.open({ motion: "instant" });
		};
		t.addEventListener("pointerdown", this.onpointerdown);
		t.addEventListener("mousedown", this.onmousedown);
		t.addEventListener("click", this.onclick);
		t.addEventListener("keydown", this.onaltarrow, true);
		// on the input, so it runs before handlers the host adds there (a grid row's arrow keys)
		(this.input_el || t).addEventListener("keydown", this.onkeydown);
	}

	run_shortcut(e) {
		if (e.key !== "Enter" || !(e.ctrlKey || e.metaKey)) return false;
		const index = (this.opts.actions || []).findIndex((a) => a.shortcut === "ctrl+enter");
		const el = index >= 0 && this.action_els[index];
		// the button may have been removed
		if (!el || el.hidden || !el.isConnected) return false;
		// in a dialog Ctrl+Enter saves it, as with the classic field
		if (this.trigger_el.closest(".modal")) return false;
		e.preventDefault();
		el.click();
		return true;
	}

	/** Name the field and its list for screen readers; the placeholder must not name it. */
	set_label(label) {
		this.opts.label = label || undefined;
		if (!this.input_el) return;
		if (label) this.input_el.setAttribute("aria-label", label);
		else this.input_el.removeAttribute("aria-label");
	}

	get types_in_field() {
		return !!this.input_el && !this.opts.hide_search && !this.opts.panel_search;
	}

	// the field shows its value until the user types
	get caret_keys() {
		if (!this.input || !this.input.value) return false;
		return this.input !== this.input_el || !!this.typed;
	}

	set_hide_search(hide) {
		this.opts.hide_search = !!hide;
		if (!this.input_el) return;
		this.trigger_el.toggleAttribute("data-select", !!hide);
		// a phone keyboard comes with the first tap only where the field takes typing
		const inputmode = hide || this.opts.panel_search ? "none" : "search";
		const changed = this.input_el.getAttribute("inputmode") !== inputmode;
		this.input_el.setAttribute("inputmode", inputmode);
		// a phone reads inputmode only on focus: a tapped field that now takes typing (Select
		// mode with too many rows) focuses again, so its keyboard still comes with the tap
		if (
			changed &&
			inputmode === "search" &&
			last_press_touch &&
			document.activeElement === this.input_el
		) {
			this.returning_focus = true;
			this.input_el.blur();
			this.input_el.focus({ preventScroll: true });
			this.returning_focus = false;
		}
		this.input_el.setAttribute("aria-autocomplete", hide ? "none" : "list");
		if (hide) this.input_el.setAttribute("aria-readonly", "true");
		else this.input_el.removeAttribute("aria-readonly");
		this.update_clear_button();
	}

	on_typed(text) {
		if (this.disabled) return;
		this.set_typed(true);
		this.typed_text = text;
		this.unlit_after_pick = false;
		this.step_from = null;
		const query = text.trim();
		if (!this.is_open) {
			try {
				this.open({ motion: "instant", query });
			} finally {
				if (!this.is_open) this.set_typed(false);
			}
			return;
		}
		if (query !== this.query) {
			this.on_query(query);
		} else if (!this.rows_pending) {
			this.navigated = false;
			this.highlight_default();
		}
	}

	set_typed(typed) {
		// a value set from code while typing must survive an emptied field
		if (typed && !this.typed) this.value_before_typing = this.value;
		if (!typed) this.typed_text = null;
		this.typed = typed;
		this.trigger_el.toggleAttribute("data-typed", typed);
		this.set_display();
	}

	get emptied() {
		return !!this.typed && !this.input_el.value;
	}

	// input without keydown: mobile keyboards, IME, paste, tests
	on_value_input(e) {
		// a hidden list takes no edit, from a key with Ctrl or Cmd either (cut, paste, delete a word)
		if (this.hidden_off_screen) {
			e.preventDefault();
			return;
		}
		if (this.types_in_field) return;
		// the field's text follows its value: undoing typing that is gone would only reopen the list
		if (e.inputType === "historyUndo" || e.inputType === "historyRedo") {
			e.preventDefault();
			return;
		}
		// IME still typing; compositionend handles it
		if (e.isComposing || e.inputType === "insertCompositionText") return;
		e.preventDefault();
		if (this.disabled || this.is_open) return;
		if (e.inputType.startsWith("delete")) {
			if (this.value != null) this.clear();
			return;
		}
		// paste and drop text is in dataTransfer
		const text = e.data ?? (e.dataTransfer ? e.dataTransfer.getData("text") : "");
		const query = (text || "").split("\n")[0].trim();
		if (query) this.open({ motion: "instant", query });
	}

	// use a link when there is an href, so it can open in a new tab
	make_action(action) {
		return frappe.ui.button({
			icon: action.icon,
			variant: "ghost",
			size: "xs",
			title: action.title,
			href: action.href,
			css_class: action.css_class,
			attrs: { tabindex: "-1" },
			onclick: (e) => {
				// a link must reach the desk's router; the field ignores action clicks
				if (!action.href) e.stopPropagation();
				action.onclick && action.onclick(e, this);
			},
		})[0];
	}

	// callers may also disable the value input itself (prepared reports, Data Import)
	get disabled() {
		return this.is_disabled || !!(this.input_el && this.input_el.disabled);
	}

	set_disabled(disabled) {
		this.is_disabled = !!disabled;
		const t = this.trigger_el;
		// readonly, not disabled: hosts disable the input themselves (prepared reports)
		if (this.input_el) this.input_el.readOnly = this.is_disabled;
		if (this.is_disabled) {
			t.setAttribute("aria-disabled", "true");
			t.setAttribute("data-disabled", "");
			t.setAttribute("tabindex", "-1");
			if (this.input_el) this.input_el.tabIndex = -1;
			this.close("disabled");
		} else {
			t.removeAttribute("aria-disabled");
			t.removeAttribute("data-disabled");
			// the value input takes focus
			t.setAttribute("tabindex", this.input_el ? "-1" : "0");
			if (this.input_el) this.input_el.tabIndex = 0;
		}
		this.update_clear_button();
	}

	/** Show or hide the chevron. */
	set_chevron(show) {
		// SVG elements have no hidden attribute
		if (this.chevron_el) this.chevron_el.classList.toggle("hidden", !show);
	}

	update_clear_button() {
		if (!this.clear_btn) return;
		const { clear_button } = this.opts;
		const allowed = typeof clear_button === "function" ? clear_button() : true;
		this.clear_btn.hidden = !allowed || this.value == null || this.disabled;
	}

	// the search text while typing, else the value's label
	restore_field_text() {
		if (this.typed) this.input_el.value = this.typed_text ?? this.query;
		else this.set_display();
	}

	set_display() {
		const option = this.selected;
		const text = option ? option.label : this.value == null ? null : String(this.value);
		if (this.input_el) {
			if (!this.typed) this.input_el.value = text == null ? "" : text;
			// keep the existing placeholder if none is given
			if (this.opts.placeholder != null && !this.is_open) {
				this.input_el.placeholder = this.opts.placeholder;
			}
		} else {
			this.value_el.textContent =
				text == null ? this.opts.placeholder ?? __("Select") : text;
		}
		this.value_el.toggleAttribute("data-placeholder", text == null && !this.typed);

		let html = option ? prefix_html(option, "sm") : "";
		// the value's picture doesn't belong beside a new search
		if (this.typed) html = "";
		this.prefix_el.innerHTML = html;
		this.prefix_el.hidden = !html;
		this.update_clear_button();
	}

	// ---- value ----

	get_value() {
		return this.value;
	}

	/** Set the value from code; pass `label` when the option isn't in the rows. */
	set_value(value, { label, image, avatar, silent = true } = {}) {
		const next = value == null || value === "" ? null : value;
		const changed = next !== this.value;
		// setting a new value cancels a pending clear
		if (next != null && this.pending_clear && next !== this.cleared_value) {
			this.pending_clear = false;
		}
		this.value = next;
		if (next == null) this.selected = null;
		else if (label) this.selected = { label, value: next, image, avatar };
		else this.selected = this.find_option(next);
		this.set_display();
		if (changed && !silent)
			this.opts.on_change && this.opts.on_change(this.value, this.selected);
		return this;
	}

	// clear opens the panel; on_change fires once, with the pick or null on close
	clear() {
		if (this.value == null || this.disabled) return;
		this.start_clear();
		this.set_display();
		try {
			if (!this.is_open && !this.disabled) this.open({ motion: "instant" });
		} finally {
			// panel didn't open, so finish the clear now
			if (!this.is_open) this.flush_clear();
		}
	}

	// on_change(null) waits for the close: a pick in the list cancels the clear
	start_clear() {
		this.cleared_value = this.value;
		this.cleared_option = this.selected;
		this.value = null;
		this.selected = null;
		this.pending_clear = true;
		this.clear_held = false;
	}

	// wait to finish the clear while the typed text is being looked up
	hold_clear() {
		this.clear_held = true;
	}

	release_clear() {
		this.clear_held = false;
	}

	flush_clear() {
		if (!this.pending_clear || this.clear_held) return;
		this.pending_clear = false;
		this.opts.on_change && this.opts.on_change(null, null);
	}

	// for a function source, only the last loaded rows are known
	find_option(value) {
		if (!Array.isArray(this.options)) {
			return this.normalized ? find_in(this.normalized.groups, value) : null;
		}
		for (const entry of this.options) {
			if (entry == null || is_custom(entry)) continue;
			for (const row of is_group(entry) ? entry.options : [entry]) {
				const option = normalize_option(row);
				if (option && option.value === value) return option;
			}
		}
		return null;
	}

	set_options(options) {
		this.options = options || [];
		if (this.value != null) this.selected = this.find_option(this.value) || this.selected;
		this.set_display();
		if (this.is_open) this.load();
	}

	/** The enabled option the text names (case-insensitive): by value, else by a label only one row has. */
	static match_in(options, text) {
		if (!text) return null;
		const wanted = text.toLowerCase();
		const flat = (options || [])
			.flatMap((o) => (is_group(o) ? o.options : [o]))
			.filter((o) => o && !o.disabled);
		const by_value = flat.find((o) => String(o.value).toLowerCase() === wanted);
		if (by_value) return by_value;
		const by_label = flat.filter((o) => String(o.label).toLowerCase() === wanted);
		return by_label.length === 1 ? by_label[0] : null;
	}

	/** match_in over the rows last resolved for this panel. */
	match_option(text) {
		return this.normalized ? Combobox.match_in(this.normalized.groups, text) : null;
	}

	/** True while the shown rows are not yet for the current search. */
	get rows_pending() {
		return this.request_id !== this.settled_request_id;
	}

	// ---- panel ----

	get is_open() {
		return !!this.panel;
	}

	get focus_el() {
		return this.input_el || this.trigger_el;
	}

	focus() {
		this.focus_el.focus();
	}

	open({ motion = "animated", query = "" } = {}) {
		if (this.panel || this.disabled) return;
		if (this.opts.before_open && this.opts.before_open(this) === false) return;
		this.notice = (this.opts.notice && this.opts.notice(this)) || null;
		// a pick waiting for rows after the last close is outdated, and so are its rows
		this.late_pick = null;
		this.last_request = null;

		const panel = document.createElement("div");
		const { inline } = this.opts;
		panel.className = `${
			inline ? "" : "es-menu "
		}es-combobox__panel flex flex-col overflow-hidden`;
		panel.id = this.id;
		panel.setAttribute("role", "listbox");
		panel.setAttribute("data-motion", motion);
		if (this.opts.label) panel.setAttribute("aria-label", this.opts.label);
		else if (this.trigger_el.id) panel.setAttribute("aria-labelledby", this.trigger_el.id);
		if (this.input_el) {
			panel.addEventListener("pointerdown", (e) => {
				if (!this.input || e.target !== this.input) e.preventDefault();
			});
		} else {
			panel.setAttribute("tabindex", "-1");
		}
		// set early so late async results can tell they are stale
		this.panel = panel;
		// without a search box, typing jumps to a row
		this.query = this.opts.hide_search ? "" : query;
		this.pending_typeahead = this.opts.hide_search ? query : "";
		// reset rows and filters from the last open
		this.normalized = null;
		this.has_filters = false;
		this.filters_items = null;
		this.filters_row = null;
		this.typeahead_buffer = "";
		this.pending_activate = false;
		this.unlit_after_pick = false;
		this.step_when_loaded = false;
		this.enter_when_loaded = false;
		this.step_from = null;

		this.live_el = document.createElement("div");
		this.live_el.className = "sr-only";
		this.live_el.setAttribute("aria-live", "polite");
		panel.appendChild(this.live_el);

		if (this.input_el && !this.opts.panel_search) {
			// opened by code with a search (or Select mode became Search): show it
			if (this.use_field_as_search() && query && !this.typed) {
				this.input_el.value = query;
				this.set_typed(true);
			}
		} else if (!this.opts.hide_search) {
			const search = document.createElement("div");
			search.className =
				"es-combobox__search flex items-center gap-2 shrink-0 text-ink-gray-5";
			this.input = document.createElement("input");
			this.input.className = "es-combobox__input flex-1 min-w-0 border-0 text-ink-gray-8";
			this.input.type = "text";
			this.input.setAttribute("role", "searchbox");
			this.input.setAttribute("aria-autocomplete", "list");
			this.input.setAttribute("aria-controls", this.id);
			this.input.setAttribute("autocomplete", "off");
			this.input.setAttribute("spellcheck", "false");
			this.input.placeholder = this.opts.search_placeholder || __("Search...");
			this.input.value = this.query;
			this.spinner = document.createElement("span");
			this.spinner.className = "es-spinner";
			this.spinner.setAttribute("aria-hidden", "true");
			this.spinner.hidden = true;
			search.append(this.input, this.spinner);
			panel.appendChild(search);
			this.input.addEventListener("input", () => this.on_query(this.input.value));
		} else {
			this.input = null;
		}

		this.list_el = document.createElement("div");
		// no right padding: the scrollbar gutter gives it
		this.list_el.className = "es-combobox__list flex-1 py-1 ps-1";
		this.list_el.addEventListener(
			"scroll",
			() => {
				this.maybe_load_more();
				this.update_scroll_cue();
			},
			{ passive: true }
		);
		// macOS hides scrollbars, so show a hint that the list scrolls
		// a list that grows to show every row gets no scroll to load the next page
		this.scroll_observer = new ResizeObserver(() => {
			this.update_scroll_cue();
			this.maybe_load_more();
		});
		this.scroll_observer.observe(this.list_el);
		panel.appendChild(this.list_el);

		this.filters_el = document.createElement("div");
		this.filters_el.className =
			"es-combobox__filters flex items-start gap-1 shrink-0 min-w-0 px-3 py-1 border-t border-outline-gray-1 bg-surface-gray-1 text-ink-gray-5 cursor-pointer";
		this.filters_el.hidden = true;
		this.filters_el.id = `${this.id}-filters`;
		this.filters_el.setAttribute("role", "option");
		this.filters_el.title = __("Show all filters");
		// expand filters without taking focus from search
		this.filters_expanded = false;
		this.filters_el.addEventListener("pointerdown", (e) => e.preventDefault());
		this.light_on_pointer(this.filters_el, () => this.filters_row);
		this.filters_el.addEventListener("click", () => this.toggle_filters());
		panel.appendChild(this.filters_el);
		this.render_filters();

		this.footer_el = document.createElement("div");
		this.footer_el.className =
			"es-combobox__footer flex flex-col shrink-0 p-1 border-t border-outline-gray-1";
		this.footer_el.hidden = true;
		panel.appendChild(this.footer_el);

		// add to <body> so parents with overflow: hidden don't cut it
		(inline || document.body).appendChild(panel);
		this.aria_el.setAttribute("aria-expanded", "true");
		this.aria_el.setAttribute("aria-controls", panel.id);
		this.trigger_el.setAttribute("data-state", "open");

		if (inline) {
			// on the search box: the caller may place it outside the panel
			this.input.addEventListener("keydown", (e) => this.handle_keydown(e));
			this.load();
			return;
		}

		this.onpanelkeydown = (e) => {
			if (this.block_unseen_key(e)) return;
			this.handle_keydown(e);
		};
		this.onoutside = (e) => {
			if (panel.contains(e.target) || this.trigger_el.contains(e.target)) return;
			// a scrollbar press targets <html>, so check the position
			const r = panel.getBoundingClientRect();
			const inside =
				e.clientX >= r.left &&
				e.clientX <= r.right &&
				e.clientY >= r.top &&
				e.clientY <= r.bottom;
			if (inside) return;
			this.close("outside");
		};
		this.onreposition = (e) => {
			// scrolling the list itself doesn't move the field
			if (e && e.target instanceof Node && panel.contains(e.target)) return;
			if (this.reposition_frame) return;
			this.reposition_frame = requestAnimationFrame(() => {
				this.reposition_frame = null;
				this.reposition();
			});
		};
		// close the panel when the field gets hidden
		this.trigger_observer = new ResizeObserver(() => this.onreposition());
		this.trigger_observer.observe(this.trigger_el);
		// a grid that scrolls sideways can hide the field while the window still shows it
		this.clip_parents = [];
		for (
			let el = this.trigger_el.parentElement;
			el && el !== document.body;
			el = el.parentElement
		) {
			const style = getComputedStyle(el);
			if (style.overflowX !== "visible" || style.overflowY !== "visible")
				this.clip_parents.push(el);
			// a fixed box (a sidebar drawer) is not clipped by its parents
			if (style.position === "fixed") break;
		}
		// a shortcut that opens a dialog moves focus away; the panel would stay above it
		this.onfocusin = (e) => {
			if (panel.contains(e.target) || this.trigger_el.contains(e.target)) return;
			this.close("outside");
		};
		panel.addEventListener("keydown", this.onpanelkeydown);
		// a host that focuses the field while open (a grid row) sends focus on to the search box
		this.onfieldfocus = () => {
			if (this.returning_focus || last_press_touch || !this.input || this.hidden_off_screen)
				return;
			this.input.focus({ preventScroll: true });
		};
		if (this.opts.panel_search) this.input_el.addEventListener("focus", this.onfieldfocus);
		document.addEventListener("pointerdown", this.onoutside, { capture: true });
		document.addEventListener("focusin", this.onfocusin);
		// a phone keyboard or a rotation changes the room on each side: pick the side again
		this.onresize = () => {
			this.panel?.removeAttribute("data-side");
			this.onreposition();
		};
		window.addEventListener("resize", this.onresize);
		document.addEventListener("scroll", this.onreposition, { capture: true, passive: true });
		document.addEventListener("animationend", this.onreposition, { capture: true });
		window.visualViewport?.addEventListener("resize", this.onresize);
		window.visualViewport?.addEventListener("scroll", this.onresize);

		this.load();
		// a field hidden under the sticky page header (Shift+Tab onto it) moves below it, so its list shows
		const rect = this.trigger_el.getBoundingClientRect();
		const area = visible_area();
		if (
			rect.bottom <= visible_top(this.trigger_el, area) + VIEWPORT_PAD &&
			rect.bottom > area.top
		) {
			this.trigger_el.scrollIntoView({ block: "center" });
		}
		this.reposition();
		// it may have closed already (field hidden)
		if (this.panel !== panel) return;
		panel.setAttribute("data-state", "open");

		if (this.input_el && !this.opts.panel_search) {
			if (document.activeElement !== this.input_el) {
				this.returning_focus = true;
				this.input_el.focus({ preventScroll: true });
				this.returning_focus = false;
			}
		} else if (this.input && !last_press_touch) {
			this.input.focus({ preventScroll: true });
			// cursor at the end so the typed character stays
			this.input.setSelectionRange(this.input.value.length, this.input.value.length);
		} else if (!this.input_el) {
			panel.focus({ preventScroll: true });
		}
		this.opts.on_open && this.opts.on_open(this);
	}

	reposition(from = null) {
		if (!this.panel || this.opts.inline) return;
		const t = this.trigger_el;
		const rect = t.getBoundingClientRect();
		// the field was hidden or removed
		if (!t.isConnected || (!rect.width && !rect.height)) {
			this.close("hidden");
			return;
		}
		const area = visible_area();
		const top = visible_top(t, area) + VIEWPORT_PAD;
		const bottom = area.bottom;
		// typing in the list's search box: the phone keyboard may cover the field
		const under_keyboard = touch_screen() && this.panel.contains(document.activeElement);
		// hide the panel while the field is scrolled out of view
		const off_screen =
			rect.bottom <= top ||
			(rect.top >= bottom - VIEWPORT_PAD && !under_keyboard) ||
			rect.right <= VIEWPORT_PAD ||
			rect.left >= window.innerWidth - VIEWPORT_PAD ||
			this.clip_parents.some((el) => {
				const clip = el.getBoundingClientRect();
				return (
					rect.right <= clip.left ||
					rect.left >= clip.right ||
					rect.bottom <= clip.top ||
					rect.top >= clip.bottom
				);
			});
		this.panel.style.visibility = off_screen ? "hidden" : "";
		this.keep_focus_while_hidden(off_screen);
		if (off_screen) return;
		// fixed width so long labels don't widen the panel
		const max_width = window.innerWidth - 2 * VIEWPORT_PAD;
		const width = Math.min(Math.max(Math.round(rect.width), MIN_PANEL_WIDTH), max_width);
		this.panel.style.width = `${width}px`;
		this.panel.classList.toggle("es-combobox__panel--narrow", width < NARROW_PANEL_WIDTH);

		const placed = this.panel.hasAttribute("data-side");
		this.resize_animation?.cancel();

		// limit the height so the panel doesn't cover the field
		this.panel.style.maxHeight = "";
		const natural = this.panel.offsetHeight;
		const room = {
			bottom: bottom - rect.bottom - VIEWPORT_PAD - PANEL_OFFSET,
			top: rect.top - top - PANEL_OFFSET,
		};
		// it stays on the side it opened on, or the search box jumps as the rows change
		if (!placed || room[this.side] < MIN_PANEL_HEIGHT) {
			// a server search picks the side for a full list, loading or cached, so it doesn't change sides
			const full = this.rows_pending || !this.filterable;
			const wanted = full
				? parseFloat(getComputedStyle(this.panel).maxHeight) || natural
				: natural;
			this.side = wanted > room.bottom && room.top > room.bottom ? "top" : "bottom";
		}
		const side = this.side;
		if (natural > room[side]) {
			this.panel.style.maxHeight = `${Math.max(Math.round(room[side]), MIN_PANEL_HEIGHT)}px`;
		}
		place(this.panel, rect, side, "start", PANEL_OFFSET);
		this.ease_resize(from);
	}

	ease_resize(from) {
		if (!from || matchMedia("(prefers-reduced-motion: reduce)").matches) return;
		const to = this.panel.getBoundingClientRect();
		const origin = fixed_origin();
		// a scroll only moves it, and the panel must keep up with the field
		if (Math.abs(from.height - to.height) < 1) return;
		this.resize_animation = this.panel.animate(
			[
				{ top: `${from.top - origin.top}px`, height: `${from.height}px` },
				{ top: `${to.top - origin.top}px`, height: `${to.height}px` },
			],
			// the curve menus open with (es-menu-in in menu.css)
			{ duration: RESIZE_MS, easing: "cubic-bezier(0.23, 1, 0.32, 1)" }
		);
	}

	/**
	 * Close the panel. Returns the field's `on_close` result, or, when an Enter still waits for rows,
	 * a promise for its pick (false when dropped) that Ctrl+S waits for.
	 */
	close(reason = "owner") {
		if (!this.panel || (this.opts.inline && reason !== "destroy")) return;
		const panel = this.panel;
		const typeahead = this.opts.hide_search ? this.pending_typeahead : "";
		const enter_waiting =
			this.pending_activate &&
			this.rows_pending &&
			!!(this.query || typeahead) &&
			!["escape", "select", "disabled", "hidden"].includes(reason);
		// an Enter pressed while a Down waited for the next page picks that page's first new row
		const next_page =
			this.enter_when_loaded &&
			this.loading_more?.request_id === this.request_id &&
			!["escape", "select", "disabled", "hidden"].includes(reason)
				? {
						promise: this.loading_more.promise,
						loaded: new Set(this.rows.map((r) => r.option.value)),
				  }
				: null;
		const query = this.query;
		this.panel = null;
		this.rows = [];
		this.footer_rows = [];
		this.highlighted = null;
		this.group_els = [];
		this.more_el = null;
		this.has_more = false;
		this.loading_more = null;
		this.source_rows = null;
		if (this.input_el) this.end_typing(reason);
		this.set_display();
		clearTimeout(this.debounce_timer);
		cancelAnimationFrame(this.reposition_frame);
		this.reposition_frame = null;
		this.pending_typeahead = "";
		this.scroll_observer && this.scroll_observer.disconnect();
		this.trigger_observer && this.trigger_observer.disconnect();
		this.scroll_observer = this.trigger_observer = null;
		this.typeahead_buffer = "";

		panel.removeEventListener("keydown", this.onpanelkeydown);
		this.input_el?.removeEventListener("focus", this.onfieldfocus);
		this.hidden_off_screen = this.focus_parked = false;
		document.removeEventListener("pointerdown", this.onoutside, { capture: true });
		document.removeEventListener("focusin", this.onfocusin);
		window.removeEventListener("resize", this.onresize);
		document.removeEventListener("scroll", this.onreposition, { capture: true });
		document.removeEventListener("animationend", this.onreposition, { capture: true });
		window.visualViewport?.removeEventListener("resize", this.onresize);
		window.visualViewport?.removeEventListener("scroll", this.onresize);

		this.aria_el.setAttribute("aria-expanded", "false");
		this.aria_el.removeAttribute("aria-controls");
		this.aria_el.removeAttribute("aria-activedescendant");
		this.trigger_el.removeAttribute("data-state");

		// give focus back to the field, unless the user clicked somewhere else
		const held_focus = reason !== "outside" && panel.contains(document.activeElement);
		if (reason === "escape" || reason === "tab" || reason === "select" || held_focus) {
			this.returning_focus = true;
			this.focus_el.focus({ preventScroll: true });
			this.returning_focus = false;
		}

		panel.setAttribute("data-state", "closed");
		setTimeout(() => panel.remove(), EXIT_MS + 50);
		const late_pick =
			enter_waiting || next_page
				? this.pick_when_loaded(query, typeahead, reason, next_page)
				: null;
		const committed = this.opts.on_close && this.opts.on_close(late_pick ? "select" : reason);
		if (late_pick) {
			this.hold_clear();
		} else if (reason === "disabled" || reason === "hidden") {
			// field hidden or disabled during a clear: undo the clear
			if (this.pending_clear) {
				this.pending_clear = false;
				const o = this.cleared_option;
				this.set_value(
					this.cleared_value,
					o ? { label: o.label, image: o.image, avatar: o.avatar } : {}
				);
			}
		} else if (reason !== "select") {
			this.flush_clear();
		}
		return late_pick || committed;
	}

	// The Enter pressed before the close picks, once the rows arrive, the row the list would have lit.
	// Resolves with the field's write, so Ctrl+S waits; false when dropped, so a waiting Ctrl+S is not sent.
	pick_when_loaded(query, typeahead, reason, next_page = null) {
		const token = (this.late_pick = {});
		const value_at_close = JSON.stringify(this.get_value());
		const target_at_close = this.opts.target && this.opts.target();
		const end = (result) => {
			this.release_clear();
			if (!this.is_open) this.flush_clear();
			return result;
		};
		// no pick: the field's own leave rule (free text, an exact name); it may hold the clear again
		const leave_rule = () => {
			this.release_clear();
			const committed = this.opts.on_close && this.opts.on_close(reason);
			if (!this.is_open) this.flush_clear();
			return committed;
		};
		// reopened, removed, changed by code or showing another document
		const outdated = () =>
			this.late_pick !== token ||
			!this.trigger_el.isConnected ||
			JSON.stringify(this.get_value()) !== value_at_close ||
			(this.opts.target && this.opts.target()) !== target_at_close;
		return new Promise((resolve) =>
			resolve(
				next_page
					? next_page.promise
					: this.last_request && this.last_request.query === query
					? this.last_request.promise
					: typeof this.options === "function"
					? this.options(query, { start: 0 })
					: this.options
			)
		)
			.then((rows) => {
				if (outdated()) return end(false);
				this.late_pick = null;
				const normalized = normalize_options(unpack(rows).rows);
				const option = next_page
					? normalized.groups
							.flatMap((group) => group.options)
							.find((o) => !o.disabled && !next_page.loaded.has(o.value))
					: this.late_pick_option(normalized.groups, query, typeahead);
				if (option) {
					this.release_clear();
					return this.select(option);
				}
				if (next_page) return leave_rule();
				// the field reads these rows instead of searching again
				this.normalized = normalized;
				this.settled_request_id = this.request_id;
				return leave_rule();
			})
			.catch((error) => {
				console.error(error);
				if (outdated()) return end(false);
				this.late_pick = null;
				return leave_rule();
			});
	}

	late_pick_option(groups, query, typeahead) {
		const { options, start } = this.late_pick_rows(groups);
		return typeahead
			? typeahead_match(options, (o) => o.label, typeahead, start)
			: options.find((o) => !this.filterable || matches(o, query));
	}

	// the rows a waiting Enter picks from, in list order, and where typeahead starts
	late_pick_rows(groups) {
		const options = groups.flatMap((group) => group.options).filter((o) => !o.disabled);
		const current = options.findIndex((o) => o.value === this.value);
		// the list lights the value, or the first row of a field that was empty
		const lit = current >= 0 ? current : this.value == null && !this.pending_clear ? 0 : -1;
		return { options, start: lit + 1 };
	}

	// an emptied field is cleared on leave and on Escape; other typed text goes back to the value
	end_typing(reason) {
		const el = this.input_el;
		if (
			this.emptied &&
			this.value != null &&
			this.value === this.value_before_typing &&
			!["select", "disabled", "hidden"].includes(reason)
		) {
			this.start_clear();
		}
		this.typed = false;
		this.trigger_el.removeAttribute("data-typed");
		if (this.closed_placeholder != null) {
			el.placeholder = this.closed_placeholder;
			this.closed_placeholder = null;
		}
		this.spinner.hidden = true;
	}

	// ---- rows ----

	on_query(query) {
		this.query = query;
		// a queued Enter was for the old rows
		this.pending_activate = false;
		if (typeof this.options === "function" && !this.filterable) {
			this.request_id++;
			this.highlight(null);
			this.list_el.classList.add("pointer-events-none");
			if (!this.notice) this.set_loading(true);
			clearTimeout(this.debounce_timer);
			this.debounce_timer = setTimeout(() => this.load(), DEBOUNCE_MS);
		} else if (typeof this.options === "function") {
			// preloaded rows: filter right away
			this.load();
		} else {
			this.render();
		}
	}

	load() {
		if (!this.panel) return;
		const request_id = ++this.request_id;
		if (this.notice) this.recheck_notice();
		if (this.notice) {
			this.settled_request_id = request_id;
			this.set_rows([]);
			return;
		}
		let value = this.options;
		if (typeof value === "function") {
			try {
				value = value(this.query, { start: 0 });
			} catch (error) {
				console.error(error);
				value = [];
			}
		}
		if (is_thenable(value)) {
			// a waiting Enter reuses it after the close
			this.last_request = { query: this.query, promise: value };
			this.set_loading(true);
			value.then(
				(result) => {
					if (request_id !== this.request_id || !this.panel) return;
					this.settled_request_id = request_id;
					this.set_loading(false);
					this.set_rows(result);
				},
				(error) => {
					// a waiting Enter must not reuse a failed search
					if (this.last_request && this.last_request.promise === value) {
						this.last_request = null;
					}
					if (request_id !== this.request_id || !this.panel) return;
					// keep rows pending: typed text is looked up on close
					console.error(error);
					this.set_loading(false);
					this.set_rows([]);
					this.render(__("Could not load options"));
				}
			);
			return;
		}
		this.settled_request_id = request_id;
		// an older async load may still show the spinner
		this.set_loading(false);
		this.set_rows(value);
	}

	// the list opened before the field could search (a Dynamic Link's type still saving): ask again
	recheck_notice() {
		this.opts.before_open && this.opts.before_open(this);
		if (this.opts.notice && this.opts.notice(this)) return;
		this.notice = null;
		if (this.input_el && !this.opts.panel_search && !this.use_field_as_search()) {
			this.query = "";
		}
		this.render_filters();
	}

	use_field_as_search() {
		this.input = this.opts.hide_search ? null : this.input_el;
		if (!this.input) {
			if (this.closed_placeholder != null) {
				this.input_el.placeholder = this.closed_placeholder;
				this.closed_placeholder = null;
			}
			return false;
		}
		this.closed_placeholder ??= this.input_el.placeholder;
		this.input_el.placeholder = this.opts.search_placeholder || __("Search...");
		return true;
	}

	set_rows(result) {
		const { rows, has_more } = unpack(result);
		// same array: only the filter changed
		if (rows !== this.source_rows) {
			this.source_rows = rows;
			this.normalized = normalize_options(rows);
		}
		this.next_start = this.opts.page_size || 0;
		this.empty_pages = 0;
		// a Down waiting for the next page was for the old rows
		this.step_when_loaded = false;
		this.enter_when_loaded = false;
		this.has_more = this.page_allows_more(rows, has_more);
		// ignore a page still loading for the old rows
		this.loading_more = null;
		this.render();
	}

	page_allows_more(rows, has_more) {
		const page_size = this.opts.page_size;
		if (!page_size || typeof this.options !== "function") return false;
		return has_more == null ? rows.length >= page_size : !!has_more;
	}

	update_scroll_cue() {
		const list = this.list_el;
		if (!list) return;
		const below = list.scrollHeight - list.scrollTop - list.clientHeight > 2;
		list.toggleAttribute("data-more-below", below);
	}

	maybe_load_more() {
		// a list out of sight has no height, and would load every page
		if (!this.has_more || !this.list_el?.clientHeight) return;
		const list = this.list_el;
		const remaining = list.scrollHeight - list.scrollTop - list.clientHeight;
		if (remaining < LOAD_MORE_THRESHOLD) this.load_more();
	}

	load_more() {
		if (!this.panel || !this.has_more || this.loading_more || this.rows_pending) return;
		const token = { request_id: this.request_id, query: this.query };
		this.loading_more = token;
		let value;
		try {
			value = this.options(this.query, { start: this.next_start });
		} catch (error) {
			console.error(error);
			value = [];
		}
		token.promise = Promise.resolve(value);
		const current = () =>
			this.panel && this.loading_more === token && token.request_id === this.request_id;
		Promise.resolve(value).then(
			(result) => {
				if (!current()) return;
				this.loading_more = null;
				const { rows, has_more } = unpack(result);
				const added = merge_normalized(this.normalized, normalize_options(rows));
				this.source_rows = null;
				this.next_start += this.opts.page_size;
				this.empty_pages = added.length ? 0 : this.empty_pages + 1;
				this.has_more =
					this.empty_pages < MAX_EMPTY_PAGES && this.page_allows_more(rows, has_more);
				this.append_rows(added);
			},
			(error) => {
				if (!current()) return;
				this.loading_more = null;
				console.error(error);
				this.has_more = false;
				this.step_when_loaded = false;
				this.enter_when_loaded = false;
				this.update_more_row();
				this.reposition();
			}
		);
	}

	// append rows so scroll and highlight stay
	append_rows(groups) {
		const from = this.panel.getBoundingClientRect();
		// remove the empty message when later rows arrive
		if (groups.length) this.list_el.querySelector(".es-menu__empty")?.remove();
		const size = avatar_size(has_description(groups));
		if (size !== this.avatar_size && size === avatar_size(true)) {
			this.avatar_size = size;
			for (const avatar of this.list_el.querySelectorAll(".es-menu__item > .es-avatar")) {
				avatar.dataset.size = size;
			}
		}
		for (const group of groups) {
			const last = this.group_els[this.group_els.length - 1];
			let group_el = group.group
				? this.group_els.find((el) => el.dataset.group === group.group)
				: last && !last.dataset.group && last;
			if (!group_el) {
				group_el = this.make_group_el(group);
				this.list_el.appendChild(group_el);
			}
			const reserve = group_el.dataset.reserve === "1" || needs_icon_space(group.options);
			for (const option of group.options) {
				group_el.appendChild(this.add_row({ option }, { reserve, query: this.query }));
			}
		}
		this.update_more_row();
		// a list above the field grows upward
		this.reposition(from);
		if (this.step_when_loaded) {
			const enter = this.enter_when_loaded;
			this.step_when_loaded = false;
			this.step(1);
			// an Enter pressed while the Down waited picks the row it reached, or waits for the next page
			if (enter && this.step_when_loaded) this.enter_when_loaded = true;
			else if (enter) this.activate(this.highlighted);
		}
	}

	make_group_el(group) {
		const group_el = document.createElement("div");
		group_el.className = "es-menu__group";
		group_el.setAttribute("role", "group");
		if (group.group) group_el.dataset.group = group.group;
		// rows without icon keep the space so labels line up
		if (needs_icon_space(group.options)) group_el.dataset.reserve = "1";
		if (group.group) {
			const label = document.createElement("div");
			label.className = "es-menu__group-label px-2";
			label.id = `${this.id}-g${this.group_els.length}`;
			label.textContent = group.group;
			group_el.setAttribute("aria-labelledby", label.id);
			group_el.appendChild(label);
		}
		this.group_els.push(group_el);
		return group_el;
	}

	update_more_row() {
		if (!this.list_el) return;
		if (this.more_el) {
			this.more_el.remove();
			this.more_el = null;
		}
		this.opts.on_render?.(this);
		if (!this.has_more) return;
		const more = document.createElement("div");
		more.className = "es-menu__loading";
		more.setAttribute("aria-hidden", "true");
		const spinner = document.createElement("span");
		spinner.className = "es-spinner";
		more.append(spinner, document.createTextNode(__("Loading more...")));
		this.list_el.appendChild(more);
		this.more_el = more;
		this.update_scroll_cue();
		this.maybe_load_more();
	}

	set_loading(loading) {
		if (!this.panel) return;
		this.panel.setAttribute("aria-busy", loading ? "true" : "false");
		if (this.spinner) this.spinner.hidden = !loading || !this.rows.length;
		if (loading && !this.rows.length) {
			const shape = (this.opts.loading_shape && this.opts.loading_shape()) || {};
			const rows = [
				["55%", "30%"],
				["70%", "24%"],
				["45%", "36%"],
			]
				.map(([title, line]) => this.skeleton_row(shape, title, line))
				.join("");
			const from =
				this.panel.hasAttribute("data-side") && this.panel.getBoundingClientRect();
			this.list_el.innerHTML = `<div class="es-menu__group pointer-events-none">${this.skeleton_label()}${rows}</div>`;
			this.reposition(from);
		}
	}

	// shaped like the rows the load is expected to bring
	skeleton_row(shape, title_width, line_width) {
		const bar = (width, css_class) => frappe.ui.skeleton.html({ width, css_class });
		const size = avatar_size(shape.description);
		const prefix = shape.avatar
			? `<span class="es-avatar" data-size="${size}">${bar()}</span>`
			: "";
		const line = shape.description
			? `<span class="es-menu__description">${bar(line_width, "es-combobox__bar")}</span>`
			: "";
		return `<div class="es-menu__item" aria-hidden="true">${this.skeleton_check()}${prefix}<span class="es-menu__label">${bar(
			title_width,
			"es-combobox__bar"
		)}${line}</span></div>`;
	}

	skeleton_check() {
		return "";
	}

	skeleton_label() {
		return "";
	}

	render_filters() {
		if (!this.filters_el) return;
		let filters = this.notice ? null : this.opts.filters;
		if (typeof filters === "function") filters = filters(this);
		if (is_thenable(filters)) {
			const panel = this.panel;
			filters
				.then((value) => {
					if (this.panel !== panel) return;
					this.render_filters_value(value);
					// the empty message mentions filters, so redraw it
					if (!this.rows_pending && this.normalized && !this.rows.length) this.render();
					else this.reposition();
				})
				.catch(() => {});
			return;
		}
		this.render_filters_value(filters);
	}

	render_filters_value(filters) {
		const items = Array.isArray(filters) ? filters.filter(Boolean) : filters ? [filters] : [];
		this.filters_items = filters;
		this.has_filters = items.length > 0;
		this.filters_el.replaceChildren();
		this.filters_el.hidden = !this.has_filters;
		const reachable = Array.isArray(filters) && items.length > 1;
		this.filters_el.toggleAttribute("data-skipped", !reachable);
		this.filters_row = reachable ? this.filters_row || { el: this.filters_el } : null;
		if (!this.filters_row && this.highlighted?.el === this.filters_el) this.highlight(null);
		if (!this.has_filters) return;
		const expanded = this.filters_expanded;
		this.filters_el.toggleAttribute("data-expanded", expanded);
		this.filters_el.title = expanded ? __("Show less") : __("Show all filters");
		const body = document.createElement("div");
		body.className = "es-combobox__filters-body flex items-center gap-1 flex-1 min-w-0";
		this.filters_el.appendChild(body);
		body.insertAdjacentHTML("beforeend", icon_html("list-filter", "", COMPONENT));
		const label = document.createElement("span");
		label.className = "es-combobox__filters-label shrink-0 me-0.5";
		label.textContent = __("Filtered by");
		body.appendChild(label);

		if (!Array.isArray(filters)) {
			const text = document.createElement("span");
			text.className = "es-combobox__filters-text flex-1 min-w-0 truncate text-ink-gray-7";
			text.textContent = filters;
			body.appendChild(text);
		} else {
			const shown = expanded ? items : items.slice(0, 1);
			for (const item of shown) {
				// chip text can be cut; the title shows it in full
				const chip = frappe.ui.tag({
					label: String(item),
					size: "sm",
					variant: "outline",
					title: expanded ? undefined : String(item),
				});
				body.appendChild(chip[0]);
			}
			if (!expanded && items.length > 1) {
				const more = document.createElement("span");
				more.className = "es-combobox__filters-more";
				// "+2" has no letters to set its direction, so an RTL page would show "2+"
				more.dir = "ltr";
				more.textContent = `+${items.length - 1}`;
				body.appendChild(more);
			}
		}
	}

	render(empty_text) {
		if (!this.panel) return;
		const { groups, custom } = this.normalized || { groups: [], custom: [] };
		const query = this.query;
		const filter = this.filterable ? (option) => matches(option, query) : () => true;

		// also drops aria-activedescendant: the next rows reuse the ids
		this.highlight(null);
		this.rows = [];
		this.footer_rows = [];
		this.row_seq = 0;
		this.group_els = [];
		this.more_el = null;
		// its size before the new rows, so the change can ease from there
		const from = this.panel.hasAttribute("data-side") && this.panel.getBoundingClientRect();
		this.list_el.replaceChildren();
		this.list_el.classList.remove("pointer-events-none");
		this.live_el.textContent = this.notice || "";
		const view = this.view_groups(groups);
		// one avatar size for the whole list, so the names line up
		this.avatar_size = avatar_size(has_description(view));
		for (const group of view) {
			// a group's name finds its rows too
			const group_hit = this.filterable && matches({ label: group.group }, query);
			const options = group_hit ? group.options : group.options.filter(filter);
			if (!options.length) continue;
			const group_el = this.make_group_el({ ...group, options });
			const reserve = needs_icon_space(options);
			for (const option of options) {
				group_el.appendChild(this.add_row({ option }, { reserve, query }));
			}
			this.list_el.appendChild(group_el);
		}
		if (!this.rows.length) {
			const empty = document.createElement("div");
			empty.className = "es-menu__empty";
			empty.textContent =
				empty_text ||
				this.notice ||
				(query && this.has_filters
					? __("No results for {0} within the current filters", [query])
					: query
					? __("No results for {0}", [query])
					: __("No results"));
			this.list_el.appendChild(empty);
		}

		this.footer_el.replaceChildren();
		const shown = this.notice
			? []
			: [...custom, ...(this.opts.footer || [])].filter((row) =>
					row.condition ? row.condition({ query }) : true
			  );
		for (const row of shown) {
			this.footer_el.appendChild(this.add_row({ custom: row }, { query }));
		}
		this.footer_el.hidden = !shown.length;

		this.navigated = false;
		this.pointer_highlight = false;
		this.highlight_default();
		if (this.pending_typeahead) {
			const text = this.pending_typeahead;
			this.pending_typeahead = "";
			this.typeahead(text);
		}
		this.update_more_row();
		this.reposition(from);
		this.update_scroll_cue();

		// Enter pressed while loading: pick a row, not a custom row
		if (this.pending_activate) {
			this.pending_activate = false;
			if (this.highlighted && this.highlighted.option) this.activate(this.highlighted);
			else if (!this.highlighted && !this.query && this.input_el) this.close("owner");
		}
	}

	// after a clear nothing, and a custom row only if it picks a value: Enter must never pick or create at random
	highlight_default() {
		const emptied_value = this.input_el && this.emptied && this.value != null;
		if (!this.query && (this.pending_clear || emptied_value)) {
			this.highlight(null);
			return;
		}
		const enabled = this.rows.filter((r) => !r.option.disabled);
		const has_value = this.value != null && !Array.isArray(this.value);
		const current =
			!this.query && has_value ? enabled.find((r) => r.option.value === this.value) : null;
		// the value isn't in the loaded rows: Enter must keep it, not pick the first row
		if (!this.query && has_value && !current) {
			this.highlight(null);
			return;
		}
		const value_row = this.footer_rows.find((r) => r.custom.value_row);
		this.highlight(current || enabled[0] || value_row || null);
	}

	get nav_rows() {
		return [
			...this.rows,
			...(this.filters_row ? [this.filters_row] : []),
			...this.footer_rows,
		];
	}

	toggle_filters() {
		this.filters_expanded = !this.filters_expanded;
		this.render_filters_value(this.filters_items);
		this.reposition();
	}

	// keep list and footer rows apart so new pages go above the footer
	add_row(row, { reserve, query } = {}) {
		const option = row.option || {
			label:
				typeof row.custom.label === "function"
					? row.custom.label({ query: query || "" })
					: row.custom.label,
			icon: row.custom.icon,
		};
		const el = document.createElement("button");
		el.type = "button";
		el.className = "es-menu__item";
		el.setAttribute("role", "option");
		el.setAttribute("tabindex", "-1");
		el.id = `${this.id}-r${this.row_seq++}`;
		if (option.disabled) {
			el.setAttribute("data-disabled", "");
			el.setAttribute("aria-disabled", "true");
			el.disabled = true;
		}
		const selected = !!row.option && this.is_picked(option);
		el.setAttribute("aria-selected", selected ? "true" : "false");

		const prefix = prefix_html(option, this.avatar_size);
		if (prefix) {
			el.insertAdjacentHTML("beforeend", prefix);
			// the avatar's letter repeats the label
			el.lastElementChild.setAttribute("aria-hidden", "true");
		} else if (reserve) {
			const space = document.createElement("span");
			space.className = "es-menu__icon-space";
			space.setAttribute("aria-hidden", "true");
			el.appendChild(space);
		}

		const label = document.createElement("span");
		label.className = "es-menu__label";
		label.textContent = option.label || "";
		if (option.badge && option.badge.label) {
			// the badge checks the theme
			label.insertAdjacentHTML(
				"beforeend",
				frappe.ui.badge.html({
					label: option.badge.label,
					theme: option.badge.theme,
					size: "sm",
					css_class: "es-combobox__badge ms-2",
				})
			);
		}
		if (option.description) {
			const description = document.createElement("span");
			description.className = "es-menu__description";
			description.textContent = option.description;
			label.appendChild(description);
		}
		el.appendChild(label);
		el.title = [option.label, option.description].filter(Boolean).join("\n");
		if (row.option) this.mark_row(el, selected);

		// keep focus in the search box on mousedown
		el.addEventListener("pointerdown", (e) => e.preventDefault());
		this.light_on_pointer(el, () => row);
		el.addEventListener("click", () => this.activate(row));

		row.el = el;
		(row.option ? this.rows : this.footer_rows).push(row);
		return el;
	}

	// the pointer lights what it moves over, so only one row is ever lit
	light_on_pointer(el, row_of) {
		el.addEventListener("pointermove", (e) => {
			const row = row_of();
			// a finger scrolling the list doesn't light rows; a band the keys skip isn't a row
			if (e.pointerType === "touch" || !row) return;
			this.pointer_highlight = true;
			this.highlight(row, { scroll: false });
		});
	}

	is_picked(option) {
		return option.value === this.value;
	}

	// a gray row with a tick after its label, as in frappe-ui
	mark_row(el, picked) {
		if (!picked) return;
		el.setAttribute("data-state", "checked");
		el.insertAdjacentHTML(
			"beforeend",
			icon_html("check", "ms-auto shrink-0 text-ink-gray-6", COMPONENT)
		);
	}

	// the groups to draw; a subclass can add or reorder them
	view_groups(groups) {
		return groups;
	}

	// while the list is out of sight only leaving it works: no pick, edit or dialog Enter nobody sees
	block_unseen_key(e) {
		if (!this.hidden_off_screen) return false;
		// page shortcuts such as Ctrl+S, and keys like F5 or Page Down, still work
		if (e.ctrlKey || e.metaKey || e.altKey) return false;
		const edits =
			e.key.length === 1 ||
			["Backspace", "Delete", "Enter", "Home", "End"].includes(e.key) ||
			e.key.startsWith("Arrow");
		if (!edits) return false;
		e.preventDefault();
		e.stopPropagation();
		return true;
	}

	// a hidden panel drops focus: the field holds it meanwhile, so keys and Esc still work
	keep_focus_while_hidden(hidden) {
		if (hidden === !!this.hidden_off_screen) return;
		this.hidden_off_screen = hidden;
		const field = this.input_el || this.trigger_el;
		if (hidden && this.panel.contains(document.activeElement)) {
			this.focus_parked = true;
			field.focus({ preventScroll: true });
		} else if (!hidden && this.focus_parked) {
			this.focus_parked = false;
			// on a phone the keyboard would cover the field again; a tap on the search brings it back
			if (!touch_screen() && document.activeElement === field) {
				(this.input || this.panel).focus({ preventScroll: true });
			}
		}
	}

	highlight(row, { scroll = true } = {}) {
		row = row || null;
		if (row === this.highlighted) return;
		if (this.highlighted) this.highlighted.el.removeAttribute("data-highlighted");
		this.highlighted = row;
		const owner = this.input || this.input_el || this.panel;
		if (!row) {
			owner && owner.removeAttribute("aria-activedescendant");
			return;
		}
		row.el.setAttribute("data-highlighted", "");
		owner && owner.setAttribute("aria-activedescendant", row.el.id);
		// hovered row is already visible
		if (scroll) row.el.scrollIntoView({ block: "nearest" });
	}

	step(direction, edge) {
		// the shown rows are about to be replaced
		if (this.rows_pending) return;
		const rows = this.nav_rows.filter((r) => !(r.option && r.option.disabled));
		if (!rows.length) return;
		this.navigated = true;
		this.pointer_highlight = false;
		this.unlit_after_pick = false;
		this.step_when_loaded = false;
		// a move cancels an Enter that waited for the next page
		this.enter_when_loaded = false;
		let current = rows.indexOf(this.highlighted);
		// nothing lit after a pick: move on from the picked row
		if (current < 0 && this.step_from != null) {
			current = rows.findIndex((r) => r.option && r.option.value === this.step_from);
		}
		const last_row = rows.filter((r) => r.option).pop();
		if (!edge && direction > 0 && this.has_more && last_row && rows[current] === last_row) {
			this.step_when_loaded = true;
			this.load_more();
			return;
		}
		let index;
		if (edge) {
			index = direction > 0 ? 0 : rows.length - 1;
		} else {
			index =
				current >= 0
					? (current + direction + rows.length) % rows.length
					: direction > 0
					? 0
					: rows.length - 1;
		}
		this.step_from = null;
		this.highlight(rows[index]);
	}

	activate(row) {
		if (!row) return;
		// a click picks this row, not the one a waiting Down would reach
		this.step_when_loaded = false;
		this.enter_when_loaded = false;
		if (row === this.filters_row) {
			this.toggle_filters();
			return;
		}
		if (row.custom) {
			row.custom.onclick && row.custom.onclick({ query: this.query, combobox: this });
			// the row set a value, so that is the pick
			if (this.value != null) this.pending_clear = false;
			this.close("select");
			// custom row picked nothing: finish the pending clear
			this.flush_clear();
			return;
		}
		if (row.option.disabled) return;
		this.select(row.option);
	}

	/** Pick an option; returns what on_change returns. */
	select(option) {
		// after a clear any pick is a change
		const changed = option.value !== this.value || this.pending_clear;
		this.pending_clear = false;
		this.value = option.value;
		this.selected = option;
		this.set_display();
		this.close("select");
		if (changed) return this.opts.on_change && this.opts.on_change(this.value, option);
		this.opts.on_reselect && this.opts.on_reselect(option);
	}

	handle_keydown(e) {
		// leave keys to the IME while typing
		if (e.isComposing || e.keyCode === 229) return;
		const handled = () => {
			e.preventDefault();
			// the field's other handlers on the same input must not act on it too
			e.stopImmediatePropagation();
		};
		if (this.run_shortcut(e)) {
			handled();
			return;
		}
		switch (e.key) {
			case "ArrowDown":
				handled();
				this.step(1);
				break;
			case "ArrowUp":
				handled();
				if (e.altKey) this.close("owner");
				else this.step(-1);
				break;
			// typed text keeps Home and End for the caret; otherwise first and last row
			case "Home":
			case "End": {
				const home = e.key === "Home";
				if (this.caret_keys) {
					if (e.shiftKey) break;
					// macOS would scroll the page instead
					handled();
					const pos = home ? 0 : this.input.value.length;
					this.input.setSelectionRange(pos, pos);
					break;
				}
				handled();
				this.step(home ? 1 : -1, true);
				break;
			}
			case "Enter":
				handled();
				// rows still loading: pick when they arrive (see render)
				if (this.rows_pending) this.pending_activate = true;
				else if (this.step_when_loaded) this.enter_when_loaded = true;
				else if (this.highlighted) this.activate(this.highlighted);
				else if (!this.query) this.close("owner");
				break;
			case "Escape":
				handled();
				this.close("escape");
				break;
			case "Tab": {
				// Tab moves on and picks the typed text or the chosen row
				const meant = this.navigated || !!this.query;
				// ignore a row only hovered by the mouse
				const chosen = this.pointer_highlight
					? this.rows.find((r) => !r.option.disabled)
					: this.highlighted;
				const row = chosen && chosen.option && !chosen.option.disabled && chosen.option;
				const selects =
					typeof this.opts.tab_selects === "function"
						? this.opts.tab_selects({ navigated: this.navigated, query: this.query })
						: this.opts.tab_selects !== false;
				if (selects && meant && !this.rows_pending && row) {
					this.select(row);
				} else {
					this.close("tab");
				}
				// from the field, the key reaches its own handlers anyway
				if (e.target !== this.input_el) this.replay_key(e);
				break;
			}
			default:
				// a tap leaves focus in the field: typed keys go on to the search box in the list
				if (
					this.input &&
					this.input !== this.input_el &&
					e.target === this.input_el &&
					(e.key.length === 1 || e.key === "Backspace") &&
					!e.ctrlKey &&
					!e.metaKey &&
					!e.altKey
				) {
					this.input.focus({ preventScroll: true });
					break;
				}
				if (!this.input && e.key.length === 1 && !e.ctrlKey && !e.metaKey && !e.altKey) {
					// no search box: typing jumps to a row
					handled();
					if (this.pending_typeahead || this.rows_pending) {
						this.pending_typeahead = (this.pending_typeahead || "") + e.key;
					} else {
						this.typeahead(e.key);
					}
				} else if ((e.ctrlKey || e.metaKey) && !e.altKey && e.key.toLowerCase() === "s") {
					// Ctrl+S: save the typed text first, then let the form save
					const committed = this.close("owner");
					if (committed && typeof committed.then === "function") {
						handled();
						// send Ctrl+S again once done, unless the dialog closed
						const dialog = window.cur_dialog;
						const save = (result) => {
							// false: the user did something else meanwhile
							if (result === false || window.cur_dialog !== dialog) return;
							this.replay_key(e);
						};
						committed.then(save, () => save());
					}
				} else if (!this.input && (e.ctrlKey || e.metaKey || e.altKey)) {
					// block other shortcuts, like an input does
					e.stopPropagation();
				}
		}
	}

	// send a panel key to the field's own handlers (e.g. Tab adds a grid row)
	replay_key(e) {
		// field removed: send the key to body
		const el = this.input_el && this.input_el.isConnected ? this.input_el : document.body;
		const copy = new KeyboardEvent("keydown", {
			key: e.key,
			code: e.code,
			shiftKey: e.shiftKey,
			ctrlKey: e.ctrlKey,
			metaKey: e.metaKey,
			altKey: e.altKey,
			bubbles: true,
			cancelable: true,
		});
		// jQuery handlers read keyCode
		for (const p of ["keyCode", "which"]) Object.defineProperty(copy, p, { value: e.keyCode });
		el.dispatchEvent(copy);
		if (copy.defaultPrevented) e.preventDefault();
	}

	typeahead(text) {
		clearTimeout(this.typeahead_timer);
		this.typeahead_timer = setTimeout(() => (this.typeahead_buffer = ""), 1000);
		const fresh = !this.typeahead_buffer;
		this.typeahead_buffer = (this.typeahead_buffer || "") + text.toLowerCase();
		const rows = this.rows.filter((r) => !r.option.disabled);
		let current = rows.indexOf(this.highlighted);
		if (current < 0 && this.step_from != null) {
			current = rows.findIndex((r) => r.option.value === this.step_from);
		}
		this.step_from = null;
		const start = current === -1 ? 0 : current + (fresh ? 1 : 0);
		const row = typeahead_match(rows, (r) => r.option.label, this.typeahead_buffer, start);
		if (!row) return;
		this.highlight(row);
		this.navigated = true;
		this.pointer_highlight = false;
	}
};

/**
 * Makes the trigger and wires the combobox in one call. The instance is on
 * `.data("es-combobox")`.
 * @param {ComboboxOpts} opts
 * @returns {JQuery}
 * @example toolbar.append(frappe.ui.combobox({
 *     options: ["Open", "Closed"],
 *     on_change: (value) => this.filter(value),
 * }));
 */
frappe.ui.combobox = function (opts = {}) {
	return new frappe.ui.Combobox(opts).$trigger;
};

export default frappe.ui.combobox;
