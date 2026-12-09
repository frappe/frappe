import {
	can_be_empty,
	duration_text as time_text,
	GROUP_BY_KEYS,
	hook_conditions,
	is_blank,
	is_tree,
	list_of,
	rating_of,
	scale_of,
	stars_of,
	strip_like,
	value_label,
} from "./filter_utils.js";

// a picker takes ctx { df, doctype, rules, set(rules) }; its element's `destroy()` runs on close

const icon = (name) => frappe.utils.icon(name, "sm", "", "", "", true);
// a phone (or a tablet, or a phone on its side) would bring up its keyboard over the picker
const has_soft_keyboard = () =>
	window.matchMedia("(max-width: 767.98px), (pointer: coarse)").matches;

// focus once the Popover has placed its own, before typed keys are read; phones keep the keyboard down
export function focus_soon(el, ctx) {
	if (!el || ctx?.autofocus === false || has_soft_keyboard()) return;
	const take = () => {
		if (!el.isConnected) return false;
		el.focus({ preventScroll: true });
		const end = el.value?.length;
		if (end) {
			try {
				el.setSelectionRange(end, end);
			} catch {
				// a number box has no cursor position to set
			}
		}
		return true;
	};
	queueMicrotask(() => {
		if (!take()) setTimeout(take, 30);
	});
}

const rows_of = (list, rows_selector) =>
	[...list.querySelectorAll(rows_selector)].filter((el) => !el.disabled && el.offsetParent);

/** As in a Menu, a row is lit only by keys or the pointer, not by focus put there on open. */
function arrow_keys(list, rows_selector, entry = null) {
	const rows = () => rows_of(list, rows_selector);
	const focused_row = () =>
		list.contains(document.activeElement) && document.activeElement.matches(rows_selector)
			? document.activeElement
			: null;
	const light = (row) => {
		for (const el of list.querySelectorAll(rows_selector)) {
			el.toggleAttribute("data-highlighted", el === row);
		}
	};
	const lit = () => list.querySelector(`${rows_selector}[data-highlighted]`);
	list.addEventListener("focusin", (e) => {
		if (e.target.matches(rows_selector) && e.target.matches(":focus-visible, :hover")) {
			light(e.target);
		}
	});
	list.addEventListener("focusout", (e) => {
		if (!list.contains(e.relatedTarget)) light(list.querySelector(`${rows_selector}:hover`));
	});
	list.addEventListener("pointermove", (e) => {
		const row = e.target.closest(rows_selector);
		if (e.pointerType === "touch" || !row || row.disabled || row === lit()) return;
		if (focused_row()) row.focus({ preventScroll: true });
		light(row);
	});
	list.addEventListener("pointerleave", () => {
		const row = focused_row();
		light(row?.matches(":focus-visible") ? row : null);
	});
	list.addEventListener("keydown", (e) => {
		const all = rows();
		const at = all.indexOf(document.activeElement);
		// the search box inside the list already used this key
		if (at < 0 || e.defaultPrevented || e.altKey || e.ctrlKey || e.metaKey) return;
		const to = { ArrowDown: at + 1, ArrowUp: at - 1, Home: 0, End: all.length - 1 }[e.key];
		if (to == null) return;
		e.preventDefault();
		if (to < 0) entry?.focus();
		else all[Math.min(to, all.length - 1)].focus();
	});
	entry?.addEventListener("keydown", (e) => {
		if (e.key !== "ArrowDown" || e.altKey) return;
		const all = rows();
		if (!all.length) return;
		e.preventDefault();
		const at = all.indexOf(lit());
		all[at < 0 ? 0 : Math.min(at + 1, all.length - 1)].focus();
	});
}

/** Combobox-style keys: focus stays in `input`. Returns { lit, first, reset, settle }. */
export function search_keys(list, rows_selector, input) {
	let lit = null;
	let keyed = null;
	let pointer_lit = false;
	const rows = () => rows_of(list, rows_selector);
	const shown = (el) => el?.isConnected && el.offsetParent && list.contains(el);
	const light = (row, scroll = false) => {
		pointer_lit = false;
		if (row === lit) return;
		lit?.removeAttribute("data-highlighted");
		lit = row || null;
		if (!lit) return input.removeAttribute("aria-activedescendant");
		frappe.dom.set_unique_id(lit);
		lit.setAttribute("data-highlighted", "");
		input.setAttribute("aria-activedescendant", lit.id);
		if (scroll) lit.scrollIntoView({ block: "nearest" });
	};
	const key_light = (row) => {
		light(row, true);
		keyed = lit;
	};
	const reset = () => {
		keyed = null;
		light(null);
	};
	const settle = () => {
		if (!shown(keyed)) keyed = null;
		if (!shown(lit)) light(null);
	};

	list.addEventListener("pointerdown", (e) => {
		if (e.target.closest(rows_selector)) e.preventDefault();
	});
	list.addEventListener("pointermove", (e) => {
		const row = e.target.closest(rows_selector);
		if (e.pointerType === "touch" || !row || row.disabled) return;
		light(row);
		pointer_lit = true;
	});
	list.addEventListener("pointerleave", () => light(shown(keyed) ? keyed : null));
	input.addEventListener("blur", () => {
		if (!pointer_lit) reset();
	});
	input.addEventListener("keydown", (e) => {
		if (e.defaultPrevented || e.altKey || e.ctrlKey || e.metaKey) return;
		if (e.isComposing || e.keyCode === 229) return;
		const all = rows();
		const at = all.indexOf(lit);
		let to;
		if (e.key === "ArrowDown") to = Math.min(at + 1, all.length - 1);
		else if (e.key === "ArrowUp" && at >= 0) to = at - 1;
		else if (e.key === "Home" && !input.value) to = 0;
		else if (e.key === "End" && !input.value) to = all.length - 1;
		else if (e.key === "Enter" && shown(lit)) {
			e.preventDefault();
			lit.click();
			return;
		}
		if (to == null || !all.length) return;
		e.preventDefault();
		if (to < 0) reset();
		else key_light(all[to]);
	});
	return {
		lit: () => (shown(lit) ? lit : null),
		first: (n = 1) => {
			const all = rows();
			if (all.length) key_light(all[Math.min(n, all.length) - 1]);
		},
		reset,
		settle,
	};
}

/** Overlay scrollbars give no hint that more rows follow, so the list's edge fades. */
export function scroll_cue(list) {
	const update = () => {
		// what the borders don't explain is a scrollbar; RTL puts it on the left
		const style = getComputedStyle(list);
		const across = parseFloat(style.borderLeftWidth) + parseFloat(style.borderRightWidth);
		const down = parseFloat(style.borderTopWidth) + parseFloat(style.borderBottomWidth);
		const bar = list.offsetWidth - list.clientWidth - across > 0;
		const sideways_bar = list.offsetHeight - list.clientHeight - down > 0;
		const below = !bar && list.scrollHeight - list.scrollTop - list.clientHeight > 2;
		list.toggleAttribute("data-more-below", below);
		list.toggleAttribute("data-more-above", !bar && list.scrollTop > 2);
		const before = Math.abs(list.scrollLeft);
		const after = list.scrollWidth - list.clientWidth - before;
		list.toggleAttribute("data-more-start", !sideways_bar && before > 2);
		list.toggleAttribute("data-more-end", !sideways_bar && after > 2);
	};
	list.addEventListener("scroll", update, { passive: true });
	return () => requestAnimationFrame(update);
}

const FIELDTYPE_ICONS = {
	Select: "circle-dot",
	Link: "link-2",
	"Dynamic Link": "link",
	Autocomplete: "text-search",
	Date: "calendar",
	Datetime: "calendar-clock",
	Currency: "banknote",
	Float: "hash",
	Int: "hash",
	Percent: "percent",
	Duration: "timer",
	Check: "square-check",
	Data: "type",
	"Small Text": "text-align-start",
	"Text Editor": "file-text",
	Phone: "phone",
};

// a field's own icon is free text a System Manager typed: only a plain icon name is drawn
export const icon_of = (df) =>
	(/^[\w-]+$/.test(df.icon || "") && df.icon) || FIELDTYPE_ICONS[df.fieldtype] || "type";

function condition_box({ label, options, value }, on_pick) {
	const $box = $('<div class="es-filter-picker__condition" role="group"></div>').attr(
		"aria-label",
		label
	);
	const text = (v) => options.find((o) => o.value === v)?.label || "";
	const $trigger = frappe.ui.dropdown({
		button: { label: text(value), icon_right: "chevron-down", variant: "ghost" },
		options: () =>
			options.map((o) => ({
				label: o.label,
				selected: o.value === $box.condition,
				icon_right: o.value === $box.condition ? "check" : null,
				onclick: () => {
					if (o.value === $box.condition) return;
					$current.text(o.label);
					$trigger.attr("aria-label", __("Condition: {0}", [o.label]));
					$box.condition = o.value;
					on_pick(o.value);
					// the value is typed next; the menu hands focus back to its button first
					if (!has_soft_keyboard()) {
						setTimeout(() => $box.find("input:visible").first().trigger("focus"));
					}
				},
			})),
	});
	// all condition words share one cell, so the box beside it doesn't move when it changes
	let $label = $trigger.find(".es-button__label");
	if (!$label.length) $label = $('<span class="es-button__label"></span>').prependTo($trigger);
	const $current = $("<span></span>").text(text(value));
	const sizers = options.map((o) =>
		$('<span class="es-filter-picker__sizer invisible" aria-hidden="true"></span>').text(
			o.label
		)
	);
	$label
		.empty()
		.addClass("es-filter-picker__condition-label")
		.append($current, ...sizers);
	$trigger.attr("aria-label", __("Condition: {0}", [text(value)]));
	$box.condition = value;
	$box.append($trigger);
	return $box;
}

const set_options = (df) =>
	can_be_empty(df)
		? [
				{ label: __("Is set"), value: "is:set" },
				{ label: __("Is not set"), value: "is:not set" },
		  ]
		: [];

const upper_end = (condition) => ["<", "<="].includes(condition);

/** "at least 5" becomes "from 5"; "Between 5 and 9" becomes "at most 9". */
function carried_value(was, now, { value, from, to }) {
	if (is_set_condition(was) || is_set_condition(now)) return null;
	if (now === "Between" && was !== "Between" && !is_blank(value)) {
		return upper_end(was) ? { from: "", to: value } : { from: value, to: "" };
	}
	if (was === "Between" && now !== "Between") {
		const [near, far] = upper_end(now) ? [to, from] : [from, to];
		const kept = is_blank(near) ? far : near;
		if (!is_blank(kept)) return { value: kept };
	}
	return null;
}
const is_set_condition = (condition) => String(condition).startsWith("is:");
const set_rule = (condition) => [["is", condition.slice(3)]];
const condition_of = (rule) => (rule[0] === "is" ? `is:${rule[1]}` : rule[0]);
const in_order = (a, b) => (a != null && b != null && a > b ? [b, a] : [a, b]);

function show_set_hint($box, df, condition) {
	const only = is_set_condition(condition);
	$box.attr("data-only-condition", only ? "" : null);
	let $hint = $box.next(".es-filter-picker__set-hint");
	if (!$hint.length) {
		$hint = $('<p class="es-filter-picker__hint es-filter-picker__set-hint"></p>');
		$hint.insertAfter($box);
	}
	const label = __(df.label, null, df.doctype);
	$hint
		.prop("hidden", !only)
		.text(
			condition === "is:set"
				? __("Shows records where {0} has a value", [label])
				: __("Shows records where {0} is empty", [label])
		);
}

// the camera shows under the box: a scanner dialog would take focus and close the panel
function barcode_scanner(df, on_scan) {
	if (df.fieldtype !== "Barcode") {
		return { $button: $(), $area: $(), stop() {} };
	}
	const $area = $('<div class="es-filter-picker__scanner barcode-scanner" hidden></div>');
	let scanner = null;
	const hide = () => {
		scanner = null;
		$area.prop("hidden", true);
		$button.attr("aria-expanded", "false");
	};
	const stop = () => {
		scanner?.stop_scan();
		hide();
	};
	const start = () => {
		$area.prop("hidden", false);
		$button.attr("aria-expanded", "true");
		scanner = new frappe.ui.Scanner({
			container: $area,
			on_scan: (data) => {
				if (!data?.result?.text) return;
				// the scanner stops itself after a code; stopping it again would fail
				hide();
				on_scan(data.result.text);
			},
		});
		scanner.scan();
	};
	const $button = frappe.ui.button({
		icon: "scan-barcode",
		variant: "ghost",
		size: "xs",
		tooltip: __("Scan"),
		css_class: "es-filter-picker__scan",
		attrs: { "aria-expanded": "false" },
		onclick: () => (scanner ? stop() : start()),
	});
	return { $button, $area, stop };
}

function input_el({ placeholder, value = "", label, type = "text" }) {
	return $(`<input class="es-filter-picker__input" autocomplete="off">`)
		.attr({ type, placeholder, "aria-label": label || placeholder })
		.val(value);
}

// on a phone the boxes stack and lose placeholders, so a filled box shows its name
function range_boxes($from, $to) {
	const name = (text) =>
		$('<span class="es-filter-picker__box-label" aria-hidden="true"></span>').text(text);
	return [$from, name(__("From")), $to, name(__("To"))];
}

const PAGE = 20;

function matching(rows, query, text = (r) => r.label) {
	const q = query.toLowerCase();
	if (!q) return rows;
	const rank = (r) => {
		const t = String(r.label).toLowerCase();
		return t === q ? 0 : t.startsWith(q) ? 1 : 2;
	};
	const length = (r) => (rank(r) < 2 ? String(r.label).length : 0);
	return rows
		.filter((r) => String(text(r)).toLowerCase().includes(q))
		.map((r, i) => [rank(r), length(r), i, r])
		.sort((a, b) => a[0] - b[0] || a[1] - b[1] || a[2] - b[2])
		.map(([, , , r]) => r);
}

function listed_options(df) {
	if (!["Select", "Autocomplete"].includes(df.fieldtype)) return null;
	const options = Array.isArray(df.options) ? df.options : String(df.options || "").split("\n");
	return options
		.filter((o) => o !== "" && o != null)
		.map((o) => (typeof o === "object" ? o : { value: o, label: __(o, null, df.doctype) }));
}

// "eval:" filters read a form's values, which a list doesn't have
function link_filters_of(df) {
	if (!df.link_filters) return {};
	try {
		return Object.fromEntries(
			JSON.parse(df.link_filters)
				.filter(([, , , value]) => !String(value).startsWith("eval:"))
				.map(([, fieldname, condition, value]) => [fieldname, [condition, value]])
		);
	} catch {
		return {};
	}
}

// any form of get_query (filters, { filters, query }, a method) as search_link's arguments
function query_args(get_query) {
	const q = typeof get_query === "function" ? get_query() : get_query;
	if (typeof q === "string") return { query: q };
	if (!$.isPlainObject(q)) return {};
	if (q.query || q.filters) return q;
	return { filters: q };
}

function search_filters(df, filters, people) {
	const own = link_filters_of(df);
	// a form may take end groups only; a tree filter picks a group for everything under it
	if (is_tree(df)) delete own.is_group;
	if (Array.isArray(filters)) {
		return [...filters, ...Object.entries(own).map(([field, rule]) => [field, ...rule])];
	}
	const all = { ...filters, ...own, ...(people ? { ignore_user_type: 1 } : {}) };
	return Object.keys(all).length ? all : undefined;
}

const NOT_SET = "\u0000not set";
const asked_people = new Map(); // person -> their lookup

/** Looks up people the desk hasn't met, once; a failed lookup is retried. Resolves true if any of them is now known. */
export async function load_people(users) {
	const wanted = [...new Set(users)].filter(
		(u) => u && u !== NOT_SET && !frappe.boot.user_info[u]
	);
	const unknown = wanted.filter((u) => !asked_people.has(u));
	if (unknown.length) {
		const lookup = frappe
			.xcall("frappe.desk.form.load.get_user_info_for_viewers", { users: unknown }, "QUERY")
			.then((found) => {
				frappe.update_user_info(found || {});
				return Object.keys(found || {}).length > 0;
			})
			.catch(() => {
				unknown.forEach((u) => asked_people.delete(u));
				return false;
			});
		unknown.forEach((u) => asked_people.set(u, lookup));
	}
	// a lookup already on its way for someone is waited for, not skipped
	await Promise.all(new Set(wanted.map((u) => asked_people.get(u))));
	return wanted.some((u) => frappe.boot.user_info[u]);
}
const STANDARD_USERS = ["Administrator", "Guest"];

// sites that don't show titles in links send search fields without the ID
function person_name({ value, label, description }) {
	if (label && label !== value) return strip_html(label);
	const rest = strip_html(description || "")
		.split(", ")
		.filter((part) => part && part !== value);
	return rest.join(", ") || value;
}
export function values(ctx) {
	const { df } = ctx;
	const [rule] = ctx.rules;
	const people = df.fieldtype === "Link" && df.options === "User";
	const tree = is_tree(df);
	const like = df.match === "like";
	const single = tree || like;
	const listed = listed_options(df);
	const counts = typeof df.counts === "function" ? df.counts() : !!df.counts;

	let positive = rule
		? ["=", "in", "descendants of (inclusive)", "like"].includes(rule[0]) ||
		  (rule[0] === "is" && rule[1] !== "set")
		: !["!=", "not in", "not like"].includes(ctx.condition);
	let picked = [];
	if (rule?.[0] === "is") picked = [NOT_SET];
	else if (["in", "not in"].includes(rule?.[0])) picked = list_of(rule[1]);
	else if (rule) picked = [like ? strip_like(rule[1]) : rule[1]];
	// a tick changes a row where it is, as in the MultiCombobox
	let pinned = picked.slice();
	let query = "";
	let answered = "";
	let enter_waiting = false;
	let down_waiting = 0;
	let gone = false;
	let rows = [];
	let start = 0;
	let more = false;
	let loading = false;
	let failed = false;
	let request = 0;
	const known = new Map(); // value -> row, so a pick keeps its label and picture
	let pictured = false;
	let counting = null;
	const not_set = { value: NOT_SET, label: __("Not Set") };
	// values come back from the filter rows as text ("0" for 0), so they compare as text
	const is_picked = (value) => picked.some((p) => String(p) === String(value));

	const $root = $('<div class="es-filter-picker es-filter-picker--values"></div>');
	const $tools = $('<div class="es-filter-picker__tools"></div>').appendTo($root);
	const $list = $('<div class="es-filter-picker__list" role="listbox" tabindex="-1"></div>')
		.attr({
			"aria-label": __(df.label, null, df.doctype),
			"aria-multiselectable": single ? null : "true",
		})
		.appendTo($root);
	frappe.dom.set_unique_id($list);
	const $end = $('<div class="es-filter-picker__end shrink-0 h-px" aria-hidden="true"></div>');
	const cue = scroll_cue($list[0]);
	const $status = $('<span class="sr-only" role="status"></span>');

	// a tree gets the search alone: the server has no "not under"
	const $field = $('<label class="es-filter-picker__search"></label>');
	const $search = input_el({
		placeholder: __("Search {0}", [__(df.label, null, df.doctype)]),
	}).attr("aria-controls", $list.attr("id"));
	const $clear = frappe.ui
		.button({ icon: "x", size: "xs", variant: "ghost", tooltip: __("Clear search") })
		.prop("hidden", true)
		.on("click", () => {
			$search.val("").trigger("input");
			if (has_soft_keyboard()) $search.trigger("blur");
			else $search.trigger("focus");
		});
	const $spinner = $('<span class="es-spinner" aria-hidden="true" hidden></span>');
	$field.append(icon("search"), $search, $spinner, $clear);
	const search = frappe.utils.debounce(() => {
		start = 0;
		load();
	}, 250);
	$search.on("input", () => {
		query = $search.val().trim();
		if (!query) pinned = picked.slice();
		$clear.prop("hidden", !query);
		enter_waiting = false;
		down_waiting = 0;
		search();
	});
	// Enter or Down before the search answers waits for its rows, not old ones
	$search.on("keydown", (e) => {
		if (!["Enter", "ArrowDown"].includes(e.key) || !query) return;
		if (e.originalEvent?.isComposing || e.keyCode === 229) return;
		const waiting = answered !== query || (loading && !start);
		if (!waiting && (e.key === "ArrowDown" || keys.lit())) return;
		e.preventDefault();
		if (!waiting) return pick_first();
		if (e.key === "Enter") enter_waiting = true;
		else down_waiting += 1;
		search.flush();
	});
	const keys = search_keys($list[0], ".es-menu__item", $search[0]);
	if (tree) {
		$tools.append($field);
	} else {
		const match = [
			{ label: __("Is"), value: "is" },
			{ label: __("Is not"), value: "not" },
		];
		const $box = condition_box(
			{
				label: __(df.label, null, df.doctype),
				options: match,
				value: positive ? "is" : "not",
			},
			(value) => {
				positive = value === "is";
				if (picked.length) save();
				render();
			}
		);
		$tools.append($box.addClass("flex-1").append($field));
	}

	function option_of(value) {
		if (value === NOT_SET) return not_set;
		if (known.has(String(value))) return known.get(String(value));
		if (people && value === frappe.session.user) return me_option();
		const label = value_label(df, value);
		return { value, label, description: people && label !== value ? value : null };
	}

	function save() {
		if (!picked.length) return ctx.set([]);
		if (picked[0] === NOT_SET) return ctx.set([["is", positive ? "not set" : "set"]]);
		if (tree) return ctx.set([["descendants of (inclusive)", picked[0]]]);
		if (like) return ctx.set([[positive ? "like" : "not like", `%${picked[0]}%`]]);
		if (picked.length === 1) return ctx.set([[positive ? "=" : "!=", picked[0]]]);
		ctx.set([[positive ? "in" : "not in", picked.slice()]]);
	}

	function toggle(value) {
		if (single && is_picked(value)) return;
		if (is_picked(value)) {
			picked = picked.filter((v) => String(v) !== String(value));
		} else if (single || value === NOT_SET || picked[0] === NOT_SET) {
			// a tree has no Is not: a record picked keeps its branch
			if (tree && value !== NOT_SET) positive = true;
			// "Not set" is a filter of its own: it can't join values
			picked = [value];
			// the new pick replaces the old ones, so Selected shows it
			pinned = picked.slice();
		} else {
			picked = [...picked, value];
		}
		save();
		render();
	}

	function shows_not_set() {
		return (
			can_be_empty(df) &&
			not_set.label.toLowerCase().startsWith(query.toLowerCase()) &&
			!rows.some((r) => r.value === NOT_SET)
		);
	}

	function pick_first() {
		const shown = shows_not_set() ? [not_set, ...rows] : rows;
		const first = single ? shown[0] : shown.find((r) => !is_picked(r.value));
		if (first && !is_picked(first.value)) toggle(first.value);
	}

	function row_el(option) {
		const selected = is_picked(option.value);
		const $row = $(
			'<button type="button" class="es-menu__item" role="option" tabindex="-1"></button>'
		).attr("aria-selected", selected ? "true" : "false");
		const mark = icon(positive ? "check" : "minus");
		$row.append(
			single
				? '<span class="es-combobox__radio" aria-hidden="true"></span>'
				: `<span class="es-combobox__check" aria-hidden="true">${mark}</span>`
		);
		if (pictured && !people) {
			$row.addClass("es-filter-picker__person").append(
				option.value === NOT_SET
					? '<span class="es-menu__icon-space"></span>'
					: frappe.ui.avatar.html({
							label: option.label,
							image: option.image,
							shape: "square",
							size: "sm",
					  })
			);
		}
		if (people) {
			$row.addClass("es-filter-picker__person").append(
				option.value === NOT_SET
					? '<span class="es-menu__icon-space"></span>'
					: frappe.ui.avatar.html({
							label: (option.value === frappe.session.user
								? frappe.user_info(option.value).fullname
								: option.label
							).replace(/^_+/, ""),
							image: frappe.user_info(option.value)?.image,
							size: "sm",
					  })
			);
		}
		const $label = $('<span class="es-menu__label"></span>').text(option.label);
		if (option.description && option.description !== option.label) {
			$label.append(
				$('<span class="es-menu__description"></span>').text(option.description)
			);
		}
		$row.append($label);
		$row.on("click", () => toggle(option.value));
		if (option.count != null) {
			$row.append($('<span class="es-filter-picker__count"></span>').text(option.count));
		}
		$row.data("value", option.value);
		return $row;
	}

	function header_el(title, clear) {
		const $header = $('<div class="es-filter-picker__group"></div>');
		$header.append($('<span class="es-menu__group-label"></span>').text(title));
		if (clear) {
			$header.append(
				$('<button type="button" class="es-filter-picker__clear"></button>')
					.text(__("Clear"))
					.on("click", () => {
						picked = [];
						save();
						render();
						// the link is gone: focus stays in the picker, so Escape still closes it
						if (!has_soft_keyboard()) $search.trigger("focus");
					})
			);
		}
		return $header;
	}

	const drawn = new Map();
	function render() {
		const top = $list.scrollTop();
		$list.children().detach();
		const shown = new Set();
		const add = (key, make) => {
			if (!drawn.has(key)) drawn.set(key, make());
			shown.add(key);
			return drawn.get(key).appendTo($list);
		};
		// a row whose count, name or second line changes is drawn fresh
		const add_row = (option) =>
			add(
				`o:${positive}:${pictured}:${option.value}:${option.count ?? ""}:${option.label}:${
					option.description || ""
				}`,
				() => row_el(option)
			).attr("aria-selected", is_picked(option.value) ? "true" : "false");
		const is_pinned = (value) => pinned.some((p) => String(p) === String(value));
		const show_pinned = !listed && pinned.length && !query;
		const rest = show_pinned ? rows.filter((r) => !is_pinned(r.value)) : rows;
		const unpicked =
			shows_not_set() && !(show_pinned && is_pinned(NOT_SET)) ? [not_set, ...rest] : rest;
		const own_clear = ctx.clear !== false && picked.length;
		if (listed && ctx.clear !== false && !query) {
			const title = !picked.length
				? positive
					? __("Select values to filter")
					: __("Select values to exclude")
				: positive
				? __("{0} selected", [picked.length])
				: __("{0} excluded", [picked.length]);
			add(`h:count:${title}:${own_clear}`, () => header_el(title, own_clear));
		} else if (show_pinned) {
			const title = positive ? __("Selected") : __("Excluded");
			add(`h:selected:${title}:${own_clear}`, () => header_el(title, own_clear));
			pinned.forEach((v) => add_row(option_of(v)));
			if (unpicked.length || loading) add("h:all", () => header_el(__("All")));
		}
		unpicked.forEach(add_row);
		for (const key of [...drawn.keys()]) if (!shown.has(key)) drawn.delete(key);
		$spinner.prop("hidden", !loading || Boolean(start));
		if (loading) {
			const mark = frappe.ui.skeleton.html({
				css_class: `es-filter-picker__ghost-mark ${
					single ? "rounded-full" : "rounded-sm"
				}`,
			});
			const avatar = people
				? frappe.ui.skeleton.html({ css_class: "size-5 shrink-0 rounded-full" })
				: "";
			$list.append(
				$('<div class="es-filter-picker__loading" aria-hidden="true"></div>').append(
					["40%", "50%", "60%"].map(
						(width) =>
							`<div class="es-filter-picker__ghost flex items-center gap-2 min-h-8 px-2">${mark}${avatar}${frappe.ui.skeleton.html(
								{ width, height: "10px" }
							)}</div>`
					)
				)
			);
		} else if (failed) {
			$list.append(
				$('<div class="es-menu__empty"></div>').text(
					__("Couldn't load {0}", [__(df.options)])
				)
			);
		} else if (!unpicked.length && query) {
			$list.append(
				$('<div class="es-menu__empty"></div>').text(__("No results for {0}", [query]))
			);
		} else if (!rows.length && !picked.length) {
			$list.append(
				$('<div class="es-menu__empty"></div>').text(
					listed
						? __("No options to pick")
						: counts
						? __("Nothing to pick yet")
						: __("There are no {0} records yet", [__(df.options)])
				)
			);
		}
		$list.append($end, $status);
		$status.text(loading && start ? __("Loading more...") : "");
		$list.scrollTop(top);
		keys.settle();
		cue();
	}

	let counted;
	async function load_counts() {
		if (!counted) {
			loading = true;
			render();
			// one count query while typing goes on; a failed one is asked again on the next key
			counting = counting || fetch_counts();
			const found = await counting.catch(() => null);
			if (gone) return;
			loading = false;
			failed = !found;
			if (!found) counting = null;
			else {
				counted = found;
				counted.forEach((r) => known.set(String(r.value), r));
			}
		}
		rows = matching(counted || [], query, (r) => r.search || r.label);
		render();
		answer(query);
	}

	async function fetch_counts() {
		if (df.fieldname === "_user_tags") {
			const { stats } = await frappe.xcall("frappe.desk.reportview.get_sidebar_stats", {
				stats: ["_user_tags"],
				doctype: ctx.doctype,
				filters: ctx.others,
			});
			return (stats._user_tags || [])
				.map(([tag, count], i, all) =>
					i === all.length - 1
						? { ...not_set, count }
						: { value: tag, label: tag, count }
				)
				.filter((r) => r.count);
		}
		const keys = GROUP_BY_KEYS;
		const counts = await frappe.xcall("frappe.desk.listview.get_group_by_count", {
			doctype: ctx.doctype,
			current_filters: ctx.others,
			field: Object.keys(keys).find((key) => keys[key] === df.fieldname) || df.fieldname,
		});
		const me = frappe.session.user;
		const list = counts
			.filter((c) => c.count)
			.sort((a, b) => (b.name === me) - (a.name === me))
			.map((c) => {
				if (c.name == null) return { ...not_set, count: c.count };
				if (people && c.name === me) return { ...me_option(), count: c.count };
				const label = c.title || (people ? frappe.user.full_name(c.name) : c.name);
				const description = people ? undefined : c.description;
				const search = [label, c.name, description].filter(Boolean).join(" ");
				return { value: c.name, label, description, count: c.count, search };
			});
		if (people) await add_pictures(list);
		return list;
	}

	function add_pictures(list) {
		return load_people(list.map((option) => option.value));
	}

	function standard_users(found) {
		const q = query.toLowerCase();
		return STANDARD_USERS.filter(
			(user) =>
				user !== frappe.session.user &&
				user.toLowerCase().includes(q) &&
				!found.some((r) => r.value === user)
		).map((user) => {
			const option = { value: user, label: frappe.user.full_name(user), description: user };
			known.set(user, option);
			return option;
		});
	}

	function me_option() {
		const me = frappe.session.user;
		const name = frappe.user_info(me).fullname;
		const label = __("Me");
		return { value: me, label, description: me, search: `${label} ${name} ${me}` };
	}

	function me_first(list, add) {
		const me = frappe.session.user;
		const rest = list.filter((o) => o.value !== me);
		if (!add && rest.length === list.length) return list;
		const mine = me_option();
		known.set(me, mine);
		return [mine, ...rest];
	}

	function answer(asked) {
		if (gone) return;
		if (asked !== answered) keys.reset();
		answered = asked;
		if (asked !== query) return;
		if (down_waiting) keys.first(down_waiting);
		if (enter_waiting) keys.lit() ? keys.lit().click() : pick_first();
		else if (asked && !keys.lit()) {
			// the row Enter picks is lit while typing, as in a combobox
			const rows = [...$list[0].querySelectorAll(".es-menu__item")];
			const at = single ? 0 : rows.findIndex((row) => row.ariaSelected !== "true");
			if (rows[at]) keys.first(at + 1);
		}
		down_waiting = 0;
		enter_waiting = false;
	}

	async function load() {
		if (counts) return load_counts();
		const asked = query;
		if (listed) {
			rows = matching(listed, query);
			rows.forEach((r) => known.set(String(r.value), r));
			render();
			return answer(asked);
		}
		const id = ++request;
		loading = true;
		failed = false;
		if (!start) rows = [];
		render();
		// people filters cover everyone who can own or be assigned a document
		const { query: method, filters, ...extra } = query_args(ctx.get_query);
		let page;
		try {
			page = await frappe.call({
				method: "frappe.desk.search.search_link",
				type: "GET",
				args: {
					...extra,
					doctype: df.options,
					txt: query,
					query: method,
					page_length: PAGE,
					start,
					reference_doctype: ctx.doctype,
					link_fieldname: df.fieldname,
					filters: search_filters(df, filters, people),
					include_image: people ? 0 : 1,
				},
				no_spinner: true,
				silent: true,
			});
		} catch {
			failed = id === request;
		}
		if (gone || id !== request) return;
		const found = (page?.message || []).map((r) => {
			const option = people
				? { value: r.value, label: person_name(r), description: r.value }
				: {
						value: r.value,
						label: strip_html(r.label || r.value),
						description: strip_html(r.description || ""),
						image: r.image,
				  };
			known.set(String(option.value), option);
			// the chip reads the same name the row showed, for records the desk hasn't seen
			if (option.label !== option.value) {
				frappe.utils.add_link_title(df.options, option.value, option.label);
			}
			return option;
		});
		if (people) {
			await add_pictures(found);
			if (gone || id !== request) return;
		}
		pictured = pictured || found.some((option) => option.image);
		more = found.length === PAGE;
		const asks_me = !query || __("Me").toLowerCase().startsWith(query.toLowerCase());
		const add_me = !start && asks_me && !method && !filters;
		const built_in =
			people && !start && query && !method && !filters ? standard_users(found) : [];
		rows = start ? [...rows, ...found] : [...found, ...built_in];
		if (people) rows = me_first(rows, add_me);
		start += found.length;
		loading = false;
		render();
		answer(asked);
	}

	const observer = new IntersectionObserver(
		(entries) => {
			if (entries.some((e) => e.isIntersecting) && more && !loading) load();
		},
		{ root: $list[0], rootMargin: "48px" }
	);
	observer.observe($end[0]);

	load();
	focus_soon($search[0], ctx);
	$root[0].destroy = () => {
		gone = true;
		search.cancel();
		observer.disconnect();
	};
	return $root[0];
}

const DAY_CONDITIONS = ["=", "<", ">", "<=", ">="];

const PERIODS = [
	["today", "yesterday"],
	["this week", "last week", "this month", "last month", "this quarter", "last quarter"],
	["last 7 days", "last 30 days", "last 90 days"],
	["next 7 days", "next 30 days", "next month"],
];

const nearby_days = () => [
	[__("Today"), () => period_range("today")[0]],
	[__("Yesterday"), () => period_range("yesterday")[0]],
];
// "on or after" takes the first day of a period, "on or before" the last
const start_days = () => [
	nearby_days(),
	[
		[__("Start of this week"), () => period_range("this week")[0]],
		[__("Start of this month"), () => period_range("this month")[0]],
		[__("Start of this quarter"), () => period_range("this quarter")[0]],
		[__("Start of this year"), () => period_range("this year")[0]],
	],
];
const end_days = () => [
	nearby_days(),
	[
		[__("End of last week"), () => period_range("last week")[1]],
		[__("End of last month"), () => period_range("last month")[1]],
		[__("End of last quarter"), () => period_range("last quarter")[1]],
		[__("End of last year"), () => period_range("last year")[1]],
	],
];
const days_for = (condition) => {
	if (condition === "=")
		return [[...nearby_days(), [__("Tomorrow"), () => period_range("tomorrow")[0]]]];
	return [">=", "<"].includes(condition) ? start_days() : end_days();
};

let period_labels;
export const period_label = (value) => {
	period_labels ??= new Map(
		frappe.ui.filter_utils
			.get_timespan_options(["Last", "Yesterday", "Today", "This", "Next"])
			.map((o) => [o.value, o.label])
	);
	return period_labels.get(value) ?? __(String(value).replace(/\b\w/g, (c) => c.toUpperCase()));
};

function period_range(value) {
	const today = moment().startOf("day");
	if (value === "today") return [today, today];
	if (value === "yesterday")
		return [today.clone().subtract(1, "day"), today.clone().subtract(1, "day")];
	if (value === "tomorrow") return [today.clone().add(1, "day"), today.clone().add(1, "day")];
	if (value === "last 6 months" || value === "next 6 months") {
		const [from, to] = value === "last 6 months" ? [-6, -3] : [3, 6];
		return [
			today.clone().add(from, "months").startOf("quarter"),
			today.clone().add(to, "months").endOf("quarter").startOf("day"),
		];
	}
	let m = value.match(/^(last|next) (\d+) days$/);
	if (m) {
		const days = Number(m[2]);
		return m[1] === "last"
			? [today.clone().subtract(days, "days"), today]
			: [today, today.clone().add(days, "days")];
	}
	m = value.match(/^(last|this|next) (week|month|quarter|year)$/);
	if (!m) return null;
	const shift = { last: -1, this: 0, next: 1 }[m[1]];
	if (m[2] === "week") {
		const start = today.clone().startOf("week").add(shift, "weeks");
		return [start, start.clone().add(6, "days")];
	}
	const start = today.clone().add(shift, m[2]).startOf(m[2]);
	return [start, start.clone().endOf(m[2]).startOf("day")];
}

function read_day(text) {
	const t = text.trim();
	if (!t) return null;
	const user_fmt = frappe.datetime.get_user_date_fmt().toUpperCase();
	const loose = user_fmt.replace("DD", "D").replace("MM", "M");
	const short_year = (f) => f.replace("YYYY", "YY");
	const formats = ["-", "/", "."].flatMap((sep) =>
		[user_fmt, loose, short_year(user_fmt), short_year(loose)].map((f) =>
			f.replace(/[-/.]/g, sep)
		)
	);
	formats.push("YYYY-MM-DD", "D MMM YYYY", "D MMMM YYYY");
	const day = moment(t, formats, true);
	return day.isValid() ? day.format("YYYY-MM-DD") : undefined;
}

export function date(ctx) {
	const { df } = ctx;
	const [rule] = ctx.rules;
	const show = (day) => (day ? frappe.datetime.str_to_user(day, false, true) : "");
	const options = [
		{ label: __("Between"), value: "Between" },
		{ label: __("On"), value: "=" },
		{ label: __("Before"), value: "<" },
		{ label: __("After"), value: ">" },
		{ label: __("On or before"), value: "<=" },
		{ label: __("On or after"), value: ">=" },
		...set_options(df),
	];
	let condition = DAY_CONDITIONS.includes(ctx.condition) ? ctx.condition : "Between";
	if (rule?.[0] === "is" || DAY_CONDITIONS.includes(rule?.[0])) condition = condition_of(rule);
	let current = rule ? { condition: rule[0], value: rule[1] } : null;
	const configs = frappe.boot.additional_filters_config;
	const choices_of = (field) =>
		(field?.options || []).map((o) =>
			typeof o === "object" ? { ...o, value: String(o.value) } : { value: o, label: o }
		);
	const hooks = hook_conditions(df).map((key) => ({
		key,
		...configs[key],
		choices: choices_of(configs[key].data),
	}));
	const hook_choice = (key, value) =>
		hooks.find((h) => h.key === key)?.choices.find((c) => String(c.value) === String(value));

	const $root = $('<div class="es-filter-picker es-filter-picker--date"></div>');
	const $head = $('<div class="es-filter-picker__head"></div>').appendTo($root);
	const $error = $('<p class="es-filter-picker__hint" role="status" hidden></p>');
	const $hint = $('<p class="es-filter-picker__hint"></p>').text(ctx.hint || "");
	const $body = $('<div class="es-filter-picker__body flex min-h-0"></div>').appendTo($root);
	const $periods = $(
		'<div class="es-filter-picker__periods" role="group" tabindex="-1"></div>'
	).attr("aria-label", __("Periods"));
	const $calendar = $('<div class="es-filter-picker__calendar"></div>');
	$body.append($periods, $calendar);
	const periods_cue = scroll_cue($periods[0]);

	const $from = input_el({ placeholder: __("From"), label: __("From date") });
	arrow_keys($periods[0], ".es-menu__item", $from[0]);
	const $to = input_el({ placeholder: __("To"), label: __("To date") });
	const $box = condition_box(
		{ label: __(df.label, null, df.doctype), options, value: condition },
		(value) => {
			// a day clicked on the calendar, waiting for the second, counts as the filter
			const was = first_day ? { condition: "=", value: first_day } : current;
			const days = first_day
				? [moment(first_day), moment(first_day)]
				: (was && span()) || [];
			condition = value;
			apply(day_rules(was, value, days));
			draw();
		}
	);

	// keep the end that still means the same: "1 – 5 Aug", then "on or after", gives 1 Aug
	function day_rules(was, now, days) {
		if (is_set_condition(now)) return set_rule(now);
		if (!was) return [];
		const single = DAY_CONDITIONS.includes(was.condition);
		const day = (d, shift = 0) =>
			d ? frappe.datetime.add_days(d.format("YYYY-MM-DD"), shift) : "";
		if (single && DAY_CONDITIONS.includes(now)) return [[now, was.value]];
		if (single && now === "Between") {
			const d = moment(was.value);
			const ends = {
				"=": [day(d), day(d)],
				">=": [day(d), ""],
				">": [day(d, 1), ""],
				"<=": ["", day(d)],
				"<": ["", day(d, -1)],
			}[was.condition];
			return ends ? [["Between", ends]] : [];
		}
		if (!single && DAY_CONDITIONS.includes(now)) {
			const [from, to] = days;
			const kept = {
				"=": day(from || to),
				">=": day(from),
				">": day(from, -1),
				"<=": day(to),
				"<": day(to, 1),
			}[now];
			return kept ? [[now, kept]] : [];
		}
		return [];
	}
	$head.append($box, $error, $hint);

	function apply(rules) {
		first_day = null;
		current = rules.length ? { condition: rules[0][0], value: rules[0][1] } : null;
		$error.prop("hidden", true);
		$from.add($to).removeAttr("aria-invalid");
		ctx.set(rules);
	}

	function span() {
		if (!current) return null;
		if (current.condition === "Timespan") return period_range(current.value);
		const choice = hook_choice(current.condition, current.value);
		if (choice?.query_value) return choice.query_value.map((day) => moment(day));
		if (current.condition === "Between") {
			const [from, to] = Array.isArray(current.value)
				? current.value
				: list_of(current.value);
			return [from ? moment(from) : null, to ? moment(to) : null];
		}
		if (current.condition === condition) return [moment(current.value), moment(current.value)];
		return null;
	}

	function fill_inputs() {
		const days = span();
		$from.val(days?.[0] ? show(days[0].format("YYYY-MM-DD")) : "");
		$to.val(days?.[1] ? show(days[1].format("YYYY-MM-DD")) : "");
		before = `${$from.val()}|${$to.val()}`;
	}

	function commit_typed() {
		const from = read_day($from.val());
		const to = condition === "Between" ? read_day($to.val()) : null;
		const bad = [from === undefined && $from.val(), to === undefined && $to.val()].find(
			Boolean
		);
		if (bad) {
			(from === undefined && $from.val() ? $from : $to).attr("aria-invalid", "true");
			$error
				.text(
					__("Can’t read “{0}”. Type a date like {1}.", [
						String(bad).trim(),
						show(frappe.datetime.get_today()),
					])
				)
				.prop("hidden", false);
			return;
		}
		if (condition !== "Between") {
			apply(from ? [[condition, from]] : []);
		} else if (!from && !to) {
			apply([]);
		} else {
			const [a, b] = in_order(from, to);
			apply([["Between", [a || "", b || ""]]]);
		}
		refresh();
	}

	// a box shown as unreadable is read again even when its text is back to what is applied
	const changed = () => `${$from.val()}|${$to.val()}` !== before || !$error.prop("hidden");
	// only typed text applies, so a period like "This Month" stays a period when the boxes are left
	let before = "";
	for (const $input of [$from, $to]) {
		$input.on("keydown", (e) => {
			if (e.key === "Enter") {
				e.preventDefault();
				commit_typed();
			}
		});
		// in the phone sheet a whole typed date is the draft at once, so Apply counts it
		$input.on("input", () => {
			if (!$input.closest(".es-bottom-sheet").length) return;
			const boxes = condition === "Between" ? [$from, $to] : [$from];
			const whole = boxes.every(($i) => {
				const day = read_day($i.val());
				return day && show(day) === $i.val();
			});
			if (whole && changed()) commit_typed();
		});
		// moving from one box to the other saves nothing yet; a period clicked next is the filter
		$input.on("blur", (e) => {
			const next = e.relatedTarget;
			if (next === $from[0] || next === $to[0] || pressing === "period") return;
			const save = () => {
				if (!gone && changed()) commit_typed();
			};
			// a calendar day pressed next adds to the typed day, so save first
			if (pressing === "calendar") return save();
			// saved once focus has landed, so the redraw keeps it on the row Tab moved to
			setTimeout(save);
		});
	}
	// a press on a period or a calendar day ends in a click on what is under it then
	let pressing = null;
	const press = (what) => () => {
		pressing = what;
		document.addEventListener("pointerup", () => (pressing = null), { once: true });
	};
	$periods.on("pointerdown", press("period"));
	$calendar.on("pointerdown", press("calendar"));

	function period_row(label, active, rule) {
		let $row;
		if (frappe.is_mobile()) {
			$row = frappe.ui.button({ label, variant: active ? "outline" : undefined });
		} else {
			const $label = $('<span class="es-menu__label"></span>').text(label);
			frappe.ui.tooltip($label, { text: label, only_on_overflow: true });
			$row = $('<button type="button" class="es-menu__item"></button>').append($label);
			if (active) $row.append(icon("check"));
		}
		return $row
			.attr("aria-pressed", active ? "true" : "false")
			.attr("data-state", active ? "checked" : null)
			.attr("data-key", JSON.stringify(rule))
			.on("click", () => {
				apply(active ? [] : [rule]);
				refresh();
				show_top();
			});
	}

	// on a phone, show the boxes and calendar at the top, not the period the redraw scrolled to
	function show_top() {
		const $scroller = $root.closest(".es-bottom-sheet .es-filter-panel__picker");
		requestAnimationFrame(() => $scroller.scrollTop(0));
	}

	// a phone has no room for forty fiscal years: one button opens them in a menu
	const hook_menus = new Map();
	function hook_menu(hook) {
		const is_on = (choice) =>
			!first_day &&
			current?.condition === hook.key &&
			String(current.value) === choice.value;
		let $menu = hook_menus.get(hook.key);
		if (!$menu) {
			$menu = frappe.ui
				.dropdown({
					button: { label: __(hook.label), icon_right: "chevron-down" },
					options: () =>
						hook_choices(hook).map((choice) => ({
							label: choice.label,
							selected: is_on(choice),
							onclick: () => {
								apply(is_on(choice) ? [] : [[hook.key, choice.value]]);
								refresh();
								show_top();
							},
						})),
				})
				.addClass("es-filter-picker__period-menu");
			hook_menus.set(hook.key, $menu);
		}
		const on = hook.choices.find(is_on);
		$menu.find(".es-button__label").text(on ? on.label : __(hook.label));
		return $menu.attr("data-state", on ? "checked" : null);
	}

	function hook_choices(hook) {
		const today = frappe.datetime.get_today();
		const now = hook.choices.find(
			({ query_value: days }) => Array.isArray(days) && days[0] <= today && today <= days[1]
		);
		return now ? [now, ...hook.choices.filter((c) => c !== now)] : hook.choices;
	}

	function draw_periods() {
		// the period clicked keeps focus once redrawn, so the keyboard (and Escape) stays here
		const active = document.activeElement;
		const focused = $periods[0].contains(active) ? active.dataset.key : null;
		$periods.find(".es-filter-picker__period-menu").detach();
		const one_day = DAY_CONDITIONS.includes(condition);
		$periods
			.empty()
			.prop("hidden", condition !== "Between" && !one_day)
			.attr("data-days", one_day ? "" : null);
		if (one_day) {
			draw_days();
			return focus_row(focused);
		}
		const timespan = !first_day && current?.condition === "Timespan" ? current.value : null;
		const other = timespan && !PERIODS.flat().includes(timespan) ? [[timespan]] : [];
		[...other, ...PERIODS].forEach((group) => {
			const $group = $(
				'<div class="es-filter-picker__period-group flex flex-col gap-0.5"></div>'
			)
				.attr("data-count", group.length)
				.appendTo($periods);
			group.forEach((value) => {
				const label = period_label(value);
				$group.append(period_row(label, timespan === value, ["Timespan", value]));
			});
		});
		for (const hook of hooks.filter((h) => h.choices.length)) {
			const $group = $(
				'<div class="es-filter-picker__period-group flex flex-col gap-0.5"></div>'
			).appendTo($periods);
			if (frappe.is_mobile()) {
				$group.append(hook_menu(hook));
				continue;
			}
			$group.prepend($('<div class="es-menu__group-label"></div>').text(__(hook.label)));
			for (const choice of hook.choices) {
				const active =
					!first_day &&
					current?.condition === hook.key &&
					String(current.value) === choice.value;
				$group.append(period_row(choice.label, active, [hook.key, choice.value]));
			}
		}
		focus_row(focused);
	}

	function focus_row(key) {
		if (!key) return;
		$periods
			.find("[data-key]")
			.filter((i, el) => el.dataset.key === key)
			.trigger("focus");
	}

	function draw_days() {
		for (const group of days_for(condition)) {
			const $group = $(
				'<div class="es-filter-picker__period-group flex flex-col gap-0.5"></div>'
			)
				.attr("data-count", group.length)
				.appendTo($periods);
			for (const [label, day_of] of group) {
				const day = day_of().format("YYYY-MM-DD");
				const active =
					!first_day && current?.condition === condition && current.value === day;
				$group.append(period_row(label, active, [condition, day]));
			}
		}
	}

	async function load_hook(hook) {
		if (hook.choices.length) return;
		const args = {};
		if (hook.depends_on) {
			const rule = (ctx.others || []).find((f) => f[1] === hook.depends_on && f[2] === "=");
			args[hook.depends_on] = rule?.[3];
		}
		configs[hook.key].data = await frappe.xcall(hook.get_field, args).catch(() => null);
		if (gone) return;
		hook.choices = choices_of(configs[hook.key].data);
		draw_periods();
		show_on_calendar();
		show_picked();
		periods_cue();
		// a fiscal year's days are known now; boxes typed into meanwhile keep their text
		if (`${$from.val()}|${$to.val()}` === before) fill_inputs();
	}

	function show_picked() {
		const list = $periods[0];
		const picked = $periods.find('[data-state="checked"]')[0];
		const seen = (el) => {
			const box = el.getBoundingClientRect();
			const view = list.getBoundingClientRect();
			return box.top >= view.top && box.bottom <= view.bottom;
		};
		if (!picked) return $periods.scrollTop(0);
		if (seen(picked)) return;
		const group = picked.closest(".es-filter-picker__period-group") || picked;
		list.scrollTop += group.getBoundingClientRect().top - list.getBoundingClientRect().top;
	}

	function view_date(days) {
		const [from, to] = days || [];
		const end = to || from;
		const today = user_today();
		if (!end) return today;
		if (from && from.isSameOrBefore(today, "day") && end.isAfter(today, "day")) return today;
		return end.toDate();
	}

	let calendar;
	let gone = false;
	let first_day = null;
	function make_calendar() {
		calendar?.destroy();
		const days = span();
		$calendar.attr("data-range", condition === "Between" ? "" : null);
		calendar = new AirDatepicker($calendar[0], {
			inline: true,
			range: condition === "Between",
			navTitles: { days: "MMMM yyyy" },
			toggleSelected: false,
			locale: one_letter_days(frappe.ui.form.get_datepicker_locale()),
			firstDay: frappe.datetime.get_first_day_of_the_week_index(),
			selectedDates: (days || []).filter(Boolean).map((d) => d.toDate()),
			startDate: view_date(days),
			onSelect: ({ date }) => {
				const picked = []
					.concat(date)
					.filter(Boolean)
					.map((d) => moment(d).format("YYYY-MM-DD"));
				if (!picked.length) return;
				if (condition !== "Between") {
					apply([[condition, picked[0]]]);
				} else if (picked.length === 1) {
					// the first click alone filters on that day only if the picker closes before the second
					first_day = picked[0];
					$from.val(show(first_day));
					$to.val("");
					before = `${$from.val()}|${$to.val()}`;
					$from.trigger("input");
					draw_periods();
					return;
				} else {
					apply([["Between", picked]]);
				}
				fill_inputs();
				draw_periods();
			},
		});
		// one day (before, after, on) is most often today
		if (condition !== "Between") {
			frappe.ui
				.button({
					label: __("Today"),
					variant: "ghost",
					css_class: "es-filter-picker__today",
					onclick: () => calendar.selectDate(user_today()),
				})
				.insertBefore($calendar.find('.air-datepicker-nav--action[data-action="next"]'));
		}
	}

	function show_on_calendar() {
		if (gone) return;
		const days = (span() || []).filter(Boolean);
		// a redrawn month would lose the click on a day being pressed
		calendar.opts.moveToOtherMonthsOnSelect = false;
		calendar.clear({ silent: true });
		if (days.length)
			calendar.selectDate(
				days.map((d) => d.toDate()),
				{ silent: true }
			);
		calendar.opts.moveToOtherMonthsOnSelect = true;
		if (pressing !== "calendar") calendar.setViewDate(view_date(span()));
	}

	function refresh() {
		fill_inputs();
		draw_periods();
		show_on_calendar();
	}

	function draw() {
		$box.find(".es-filter-picker__input").detach();
		$box.children(".es-filter-picker__box-label").remove();
		$from.attr({
			placeholder: condition === "Between" ? __("From") : __("Pick a date"),
			"aria-label": condition === "Between" ? __("From date") : __("Date"),
		});
		const empty_check = is_set_condition(condition);
		if (!empty_check) $box.append(condition === "Between" ? range_boxes($from, $to) : [$from]);
		$body.prop("hidden", empty_check);
		$hint.prop("hidden", !ctx.hint || empty_check);
		show_set_hint($box, df, condition);
		fill_inputs();
		draw_periods();
		show_picked();
		periods_cue();
		make_calendar();
	}

	draw();
	hooks.forEach(load_hook);
	setTimeout(show_picked);
	if (!is_set_condition(condition)) focus_soon($from[0], ctx);
	// a typed date not yet entered is kept, as the other pickers keep theirs
	$root[0].destroy = () => {
		if (gone) return;
		if (first_day) apply([["Between", [first_day, first_day]]]);
		else if (`${$from.val()}|${$to.val()}` !== before) commit_typed();
		gone = true;
		calendar?.destroy();
	};
	return $root[0];
}

const number_options = (df) => [
	{ label: __("Equals"), value: "=" },
	{ label: __("Not equals"), value: "!=" },
	{ label: __("Between"), value: "Between" },
	{ label: __("More than or equal"), value: ">=" },
	{ label: __("Less than or equal"), value: "<=" },
	...set_options(df),
];

// a pill clicked again lets go, so none may be picked
function choice_buttons($row, choices, on_pick) {
	const phone = frappe.is_mobile();
	$row.addClass(phone ? "es-filter-picker__choices" : "es-tab-buttons").attr(
		"data-count",
		choices.length
	);
	for (const choice of choices) {
		const $choice = (
			phone
				? frappe.ui.button({ label: choice.label })
				: $('<button type="button" class="es-pill"></button>').text(choice.label)
		).on("click", () => {
			choice.pick(choice.on());
			on_pick?.();
		});
		$choice[0].is_on = choice.on;
		$row.append($choice);
	}
	mark_choices($row);
}

function mark_choices($row) {
	$row.children().each(function () {
		const on = this.is_on();
		$(this).attr({ "aria-pressed": String(on), "data-state": on ? "active" : "inactive" });
		if (this.classList.contains("es-button"))
			$(this).attr("data-variant", on ? "outline" : null);
	});
}

// pasted "₹ 3,00,000.50" reads 300000.50; amounts may be typed short: 10k, 1.5L, 2Cr
const SHORTHAND = {
	k: 1e3,
	l: 1e5,
	lac: 1e5,
	lacs: 1e5,
	lakh: 1e5,
	lakhs: 1e5,
	m: 1e6,
	mn: 1e6,
	cr: 1e7,
	crore: 1e7,
	crores: 1e7,
};

// the site's own marks: "1.234,50" in a #.###,## format is 1234.50
const amount_text = (text, format = get_number_format()) => {
	const { decimal_str, group_sep } = window.get_number_format_info(format);
	let typed = String(text).replace(/\s/g, "");
	if (group_sep.trim()) typed = typed.split(group_sep).join("");
	if (decimal_str && decimal_str !== ".") typed = typed.split(decimal_str).join(".");
	if (/^-?\d*\.?\d+e\d*$/i.test(typed)) return typed;
	const [, body, tail] = typed.match(/^(.*?)([a-z]*)$/i);
	const word = tail.toLowerCase();
	const keeps = word === "e" || Object.keys(SHORTHAND).some((w) => word && w.startsWith(word));
	const [whole, ...rest] = body.replace(/[^\d.-]/g, "").split(".");
	const number = whole.replace(/(?!^)-/g, "") + (rest.length ? `.${rest.join("")}` : "");
	return number + (keeps ? tail : "");
};

// a number held with "." shown with the site's decimal mark: "1.5" is "1,5" in #.###,##
const site_marks = (text, format = get_number_format()) => {
	const { decimal_str } = window.get_number_format_info(format);
	return decimal_str && decimal_str !== "."
		? String(text).replace(".", decimal_str)
		: String(text);
};

const amount_value = (text) => {
	const [, number, word] = String(text).match(/^(-?[\d.]+)([a-z]+)$/i) || [];
	const times = word && SHORTHAND[word.toLowerCase()];
	if (times) return String(+(Number(number) * times).toPrecision(15));
	return /e/i.test(text) && !Number.isNaN(Number(text)) ? String(Number(text)) : String(text);
};

/** `$value.raw()` gets what was typed, `$value.raw(v)` sets it. */
function number_box({
	placeholder,
	label,
	prefix = "",
	suffix = "",
	group = false,
	format = get_number_format(),
}) {
	const $value = $('<label class="es-filter-picker__value"></label>');
	const $input = input_el({ placeholder, label }).attr("inputmode", "decimal");
	const $suffix = $(
		'<span class="es-filter-picker__affix shrink-0 text-ink-gray-5" aria-hidden="true"></span>'
	).text(suffix);
	$value.append(
		prefix
			? $(
					'<span class="es-filter-picker__affix shrink-0 text-ink-gray-5" aria-hidden="true"></span>'
			  ).text(prefix)
			: "",
		$input,
		suffix ? $suffix : ""
	);
	$value.toggleClass("es-filter-picker__value--unit", Boolean(suffix));
	let raw = "";
	let typing = false;
	let pointing = false;
	const shown = () => {
		if (!group || typing || !/\d/.test(raw) || Number.isNaN(Number(raw)))
			return site_marks(raw, format);
		const decimals = (raw.split(".")[1] || "").length;
		return format_number(Number(raw), format, decimals);
	};
	const draw = () => {
		$input.val(shown());
		$suffix.toggleClass("ps-1", raw === "");
	};
	$value.raw = (value) => {
		if (value === undefined) return raw;
		raw = value == null ? "" : String(value);
		draw();
	};
	$value.input = $input;
	$input.on("input", () => {
		const el = $input[0];
		const clean = amount_text(el.value, format);
		// the box keeps the site's decimal mark: a "." written back would read as a group mark
		const typed = site_marks(clean, format);
		if (typed !== el.value) {
			// a dropped letter or minus leaves the caret where it was
			const at = amount_text(
				el.value.slice(0, el.selectionStart ?? el.value.length),
				format
			).length;
			el.value = typed;
			el.setSelectionRange(at, at);
		}
		raw = amount_value(clean);
		$suffix.toggleClass("ps-1", raw === "");
	});
	if (group) {
		$input.on("pointerdown", () => (pointing = !typing));
		// clicking into "5,00,000" keeps the caret after the same digit once the commas go
		$input.on("pointerup", () => {
			if (!pointing) return;
			pointing = false;
			const el = $input[0];
			const at = amount_text(
				el.value.slice(0, el.selectionStart ?? el.value.length),
				format
			).length;
			typing = true;
			draw();
			el.setSelectionRange(at, at);
		});
		$input.on("focus", () => {
			if (pointing) return;
			typing = true;
			draw();
			$input[0].select();
		});
	}
	$input.on("blur", () => {
		typing = false;
		pointing = false;
		if (["-", ".", "-."].includes(raw) || Number.isNaN(Number(raw))) raw = "";
		draw();
	});
	draw();
	return $value;
}

export function number(ctx) {
	const { df } = ctx;
	if (df.fieldtype === "Duration") return duration(ctx);
	const [rule] = ctx.rules;
	const options = number_options(df);
	const percent = df.fieldtype === "Percent";
	const rating = df.fieldtype === "Rating";
	const whole = df.fieldtype === "Int";
	const start = options.some((o) => o.value === ctx.condition) ? ctx.condition : "<=";
	let condition = rule ? condition_of(rule) : start;
	const scale = scale_of(df);
	const shown = (v) => {
		if (is_blank(v)) return "";
		if (rating) return stars_of(df, Number(v));
		return Number(v);
	};
	// no minus on a field that can't be negative; amounts and quantities can be
	const limits = {
		min: rating ? 0 : df.min_value ? Number(df.min_value) : df.non_negative ? 0 : null,
		max: rating ? scale : df.max_value ? Number(df.max_value) : null,
	};
	// a percent can be below 0 or above 100 (a loss, an overrun); the slider still spans 0 to 100
	const track =
		limits.min != null && limits.max != null
			? limits
			: percent
			? { min: limits.min ?? 0, max: limits.max ?? 100 }
			: null;
	const bounded = !!track;
	const currency = df.fieldtype === "Currency";
	const code = frappe.defaults.get_default("currency");
	// a currency set per record (options name a field) has no one symbol
	const symbol = currency && !df.options ? window.get_currency_symbol(code) || "" : "";
	const on_right = currency && frappe.model.get_value(":Currency", code, "symbol_on_right");
	const box = (placeholder, label) =>
		number_box({
			placeholder,
			label,
			group: currency,
			prefix: on_right ? "" : symbol,
			// an amount reads in its currency's own format, as its chip and the list do
			format: get_number_format(currency ? code : undefined),
			suffix: on_right ? symbol : { Percent: "%", Rating: "★" }[df.fieldtype] || "",
		});
	const $from = box(__("From"), __("From"));
	const $to = box(__("To"), __("To"));
	const unit = currency || percent || rating;
	const $value = box(unit ? "0" : __("Type a number"), __(df.label, null, df.doctype));
	const [from, to] = rule?.[0] === "Between" ? list_of(rule[1]).map(shown) : [];
	$from.raw(from ?? "");
	$to.raw(to ?? "");
	$value.raw(rule && !["Between", "is"].includes(rule[0]) ? shown(rule[1]) : "");

	const $box = condition_box(
		{ label: __(df.label, null, df.doctype), options, value: condition },
		(value) => {
			const carried = carried_value(condition, value, {
				value: $value.raw(),
				from: $from.raw(),
				to: $to.raw(),
			});
			if (carried && "value" in carried) $value.raw(carried.value);
			else if (carried) {
				$from.raw(carried.from);
				$to.raw(carried.to);
			}
			condition = value;
			draw();
			save();
		}
	);
	const $extra = $('<div class="es-filter-picker__extra"></div>');
	const $root = $('<div class="es-filter-picker es-filter-picker--number"></div>').append(
		$box,
		$extra
	);

	const num = (v) => (is_blank(v) || Number.isNaN(Number(v)) ? null : flt(Number(v)));
	const stored = (v) => {
		if (v == null) return "";
		return rating ? rating_of(df, v) : v;
	};
	function save() {
		if (is_set_condition(condition)) return ctx.set(set_rule(condition));
		if (not_whole()) return;
		if (condition === "Between") {
			const [a, b] = in_order(num($from.raw()), num($to.raw()));
			return ctx.set(a == null && b == null ? [] : [["Between", [stored(a), stored(b)]]]);
		}
		const v = num($value.raw());
		ctx.set(v == null ? [] : [[condition, stored(v)]]);
	}
	const later = frappe.utils.debounce(save, 300);
	// a decimal in a whole-number field stays in the box but isn't saved
	const $whole_hint = $('<p class="es-filter-picker__hint" role="status" hidden></p>')
		.text(__("{0} takes whole numbers only", [__(df.label, null, df.doctype)]))
		.insertAfter($box);
	// only the boxes shown count: a box the condition hid keeps its text but isn't saved
	const shown_boxes = () =>
		is_set_condition(condition) ? [] : condition === "Between" ? [$from, $to] : [$value];
	const not_whole = () => whole && shown_boxes().some(($b) => $b.raw().includes("."));
	// below the minimum waits for the box to be left: "25" with a minimum of 18 starts as "2"
	const tidy = ($b, typing) => {
		const v = num($b.raw());
		if (v == null) return;
		if (limits.max != null && v > limits.max) $b.raw(limits.max);
		else if (!typing && limits.min != null && v < limits.min) $b.raw(limits.min);
	};
	// leaving both boxes, or Enter, puts a reversed range in order; From to To doesn't
	const settle = () => {
		const [a, b] = [num($from.raw()), num($to.raw())];
		if (condition !== "Between" || a == null || b == null || a <= b) return;
		const low = $to.raw();
		$to.raw($from.raw());
		$from.raw(low);
	};
	$box.on("focusout", (e) => {
		if (!$box[0].contains(e.relatedTarget)) settle();
	});
	$box.on("keydown", (e) => {
		if (e.key === "Enter") settle();
	});
	for (const $b of [$from, $to, $value]) {
		const $i = $b.input;
		if (rating) {
			$i.on("change", () => {
				if ($b.raw() !== "") $b.raw(shown(stored(num($b.raw()))));
			});
		}
		const typed = (typing) => {
			$whole_hint.prop("hidden", !not_whole());
			tidy($b, typing);
			mark_choices($extra.children(".es-filter-picker__ranges"));
			sync_slider();
			if (not_whole()) return later.cancel();
			later();
		};
		$i.on("input", () => typed(true));
		$i.on("blur", () => {
			const v = num($b.raw());
			if (v != null && limits.min != null && v < limits.min) typed(false);
		});
	}

	// Equals / Not equals take one exact value, so they get no slider or ranges
	let sync_slider = () => {};
	function draw() {
		$box.find(".es-filter-picker__value").detach();
		$box.children(".es-filter-picker__box-label").remove();
		$extra.empty();
		sync_slider = () => {};
		show_set_hint($box, df, condition);
		$whole_hint.prop("hidden", !not_whole());
		if (is_set_condition(condition)) return;
		$box.append(condition === "Between" ? range_boxes($from, $to) : [$value]);
		if (!bounded || ["=", "!="].includes(condition)) return;
		if (condition === "Between" && percent) return draw_ranges();
		if (condition === "Between" && !rating) return;
		draw_slider();
	}

	function draw_ranges() {
		const cuts = [0, 5, 10, 25, 50, 100];
		const $ranges = $('<div class="es-filter-picker__ranges" role="group"></div>')
			.attr("aria-label", __("Common ranges"))
			.appendTo($extra);
		const ranges = cuts.slice(0, -1).map((a, i) => {
			const b = cuts[i + 1];
			return {
				label: b === 100 ? `${a}+` : `${a}–${b}`,
				on: () => num($from.raw()) === a && num($to.raw()) === b,
				pick: (on) => {
					$from.raw(on ? "" : a);
					$to.raw(on ? "" : b);
					save();
					draw();
					// the redrawn range keeps focus, so the keyboard (and Escape) stays here
					$extra.find(".es-filter-picker__ranges").children().eq(i).trigger("focus");
				},
			};
		});
		choice_buttons($ranges, ranges);
	}

	function draw_slider() {
		const { min, max } = track;
		const step = rating ? 0.5 : whole ? 1 : (max - min) / 100;
		const pair = condition === "Between";
		const $track = $('<div class="es-filter-picker__slider-track"></div>');
		const knob = (label) =>
			$('<input type="range" class="es-filter-picker__slider">').attr({
				min,
				max,
				step,
				"aria-label": label,
			});
		const $low = knob(pair ? __("From") : __(df.label, null, df.doctype));
		const $high = pair ? knob(__("To")) : $();
		$track.append($low, $high);
		const paint = () => {
			// a knob's centre sits half its width in from each end; at an end the fill reaches it
			const at = (v) =>
				v <= min
					? "0%"
					: v >= max
					? "100%"
					: `calc(var(--knob-size) / 2 + (100% - var(--knob-size)) * ${
							(v - min) / (max - min)
					  })`;
			const kept = Number($low.val());
			const [a, b] = pair
				? [kept, Number($high.val())].sort((x, y) => x - y)
				: [">", ">="].includes(condition)
				? [kept, max]
				: [min, kept];
			$track[0].style.setProperty("--kept-start", at(a));
			$track[0].style.setProperty("--kept-end", at(b));
			$track.toggleClass(
				"es-filter-picker__slider-track--empty",
				pair && num($from.raw()) == null && num($to.raw()) == null
			);
		};
		sync_slider = () => {
			if (pair) {
				$low.val(num($from.raw()) ?? min);
				$high.val(num($to.raw()) ?? max);
			} else {
				$low.val(num($value.raw()) ?? min);
			}
			paint();
		};
		$low.on("input", () => {
			(pair ? $from : $value).raw($low.val());
			paint();
			later();
		});
		$high.on("input", () => {
			$to.raw($high.val());
			paint();
			later();
		});
		sync_slider();
		$track.on("pointerdown", (e) => {
			if (e.target !== $track[0]) return;
			const box = $track[0].getBoundingClientRect();
			const knob_size = $low[0].offsetHeight;
			const share = Math.min(
				1,
				Math.max(0, (e.clientX - box.left - knob_size / 2) / (box.width - knob_size))
			);
			const from_start = frappe.utils.is_rtl() ? 1 - share : share;
			const near = Math.round((min + (max - min) * from_start) / step) * step;
			// a click within a few pixels of a labelled mark means that mark: 75, not 76
			const px = (n) => ((n - min) / (max - min)) * (box.width - knob_size);
			const mark = marks.find((n) => Math.abs(px(n) - px(near)) <= 4);
			const value = mark ?? near;
			const near_high =
				pair &&
				Math.abs(value - Number($high.val())) < Math.abs(value - Number($low.val()));
			(near_high ? $high : $low).val(value).trigger("input").trigger("focus");
		});
		const mark_at = (n) => (whole ? Math.round(n) : n);
		const marks = rating
			? Array.from({ length: max - min + 1 }, (_, i) => min + i)
			: [...new Set([0, 0.25, 0.5, 0.75, 1].map((f) => mark_at(min + (max - min) * f)))];
		const $scale = $('<div class="es-filter-picker__scale" aria-hidden="true"></div>');
		const unit = { Percent: "%", Rating: "★" }[df.fieldtype] || "";
		marks.forEach((n) =>
			$scale.append(
				$("<span></span>")
					.text(`${+n.toFixed(2)}${unit}`)
					.css("--at", (n - min) / (max - min))
			)
		);
		$extra.append($track, $scale);
	}

	draw();
	focus_soon((condition === "Between" ? $from : $value).input[0], ctx);
	$root[0].destroy = later.flush;
	return $root[0];
}

// the user's own today, as the form's Date field takes it, not the computer's
const user_today = () => frappe.datetime.str_to_obj(frappe.datetime.now_date());

const one_letter_days = (locale) => ({
	...locale,
	daysMin: locale.daysMin.map((day) => [...day][0]),
});

const DAY_PARTS = () => [
	[__("Morning"), "06:00", "12:00"],
	[__("Afternoon"), "12:00", "17:00"],
	[__("Evening"), "17:00", "21:00"],
];

const show_time = (hhmm) => {
	const time = moment(hhmm, "HH:mm");
	return hhmm && time.isValid() ? time.format("HH:mm") : hhmm || "";
};

/** "9", "930", "0930" or "9:30" as "HH:mm"; null when empty, undefined when not a time. */
function read_time(text) {
	const t = String(text || "").trim();
	if (!t) return null;
	const digits = /^\d{1,4}$/.exec(t) && t.padStart(t.length <= 2 ? 2 : 4, "0");
	const [h, m] = digits ? [+digits.slice(0, 2), +(digits.slice(2) || 0)] : [];
	if (digits)
		return h < 24 && m < 60 ? moment({ hour: h, minute: m }).format("HH:mm") : undefined;
	const time = moment(t, ["H:mm", "HH:mm"], true);
	return time.isValid() ? time.format("HH:mm") : undefined;
}

export function time(ctx) {
	const { df } = ctx;
	const [rule] = ctx.rules;
	const options = [
		{ label: __("Between"), value: "Between" },
		{ label: __("At"), value: "=" },
		{ label: __("Before"), value: "<" },
		{ label: __("After"), value: ">" },
		{ label: __("At or before"), value: "<=" },
		{ label: __("At or after"), value: ">=" },
		...set_options(df),
	];
	let condition = rule ? condition_of(rule) : "Between";
	const shown = (v) => (is_blank(v) ? "" : show_time(String(v).slice(0, 5)));
	const [from, to] = rule?.[0] === "Between" ? list_of(rule[1]).map(shown) : [];

	const $root = $('<div class="es-filter-picker es-filter-picker--number"></div>');
	const box = (placeholder, label, value) =>
		input_el({ placeholder, label, value: value ?? "" }).attr("inputmode", "numeric");
	const $from = box(__("From"), __("From"), from);
	const $to = box(__("To"), __("To"), to);
	const $value = box(
		__("Time"),
		__(df.label, null, df.doctype),
		rule && !["Between", "is"].includes(rule[0]) ? shown(rule[1]) : ""
	);
	const $box = condition_box(
		{ label: __(df.label, null, df.doctype), options, value: condition },
		(value) => {
			const carried = carried_value(condition, value, {
				value: $value.val(),
				from: $from.val(),
				to: $to.val(),
			});
			if (carried && "value" in carried) $value.val(carried.value);
			else if (carried) {
				$from.val(carried.from);
				$to.val(carried.to);
			}
			condition = value;
			draw();
			save();
		}
	);
	const $error = $('<p class="es-filter-picker__hint" role="status" hidden></p>');
	const $extra = $('<div class="es-filter-picker__extra"></div>');
	$root.append($box, $error, $extra);

	const boxes = () => (condition === "Between" ? [$from, $to] : [$value]);
	function show_error($bad, text) {
		$from.add($to).add($value).removeAttr("aria-invalid");
		$bad?.attr("aria-invalid", "true");
		$error.text(text || "").prop("hidden", !$bad);
	}
	function save() {
		if (is_set_condition(condition)) return show_error(), ctx.set(set_rule(condition));
		const $bad = boxes().find(($i) => read_time($i.val()) === undefined);
		if ($bad) {
			return show_error(
				$bad,
				__("Can’t read “{0}”. Type a time like {1}.", [
					$bad.val().trim(),
					show_time("09:30"),
				])
			);
		}
		if (condition === "Between") {
			const [a, b] = [read_time($from.val()), read_time($to.val())];
			if (a && b && a > b) {
				return show_error($to, __("A time range can’t cross midnight."));
			}
			show_error();
			return ctx.set(a == null && b == null ? [] : [["Between", [a || "", b || ""]]]);
		}
		show_error();
		const v = read_time($value.val());
		ctx.set(v ? [[condition, v]] : []);
	}
	const later = frappe.utils.debounce(save, 300);
	$from
		.add($to)
		.add($value)
		.on("input", () => {
			const $parts = $extra.children(".es-filter-picker__ranges");
			if ($parts.length) mark_choices($parts);
			later();
		})
		.on("blur", function () {
			const read = read_time(this.value);
			if (read) this.value = show_time(read);
			later.flush();
		});

	function draw() {
		$box.find(".es-filter-picker__input").detach();
		$box.children(".es-filter-picker__box-label").remove();
		$extra.empty();
		show_set_hint($box, df, condition);
		if (is_set_condition(condition)) return;
		$box.append(condition === "Between" ? range_boxes($from, $to) : [$value]);
		if (condition !== "Between") return;
		const $parts = $('<div class="es-filter-picker__ranges" role="group"></div>')
			.attr("aria-label", __("Parts of the day"))
			.appendTo($extra);
		choice_buttons(
			$parts,
			DAY_PARTS().map(([label, a, b]) => ({
				label,
				on: () => read_time($from.val()) === a && read_time($to.val()) === b,
				pick: (on) => {
					$from.val(on ? "" : show_time(a));
					$to.val(on ? "" : show_time(b));
					save();
					mark_choices($parts);
				},
			}))
		);
		$parts.children().each(function (i) {
			const [, a, b] = DAY_PARTS()[i];
			frappe.ui.tooltip($(this), { text: `${show_time(a)} – ${show_time(b)}` });
		});
	}

	draw();
	focus_soon((condition === "Between" ? $from : $value)[0], ctx);
	$root[0].destroy = later.flush;
	return $root[0];
}

const MINUTE = 60;
const TIME_PRESETS = [15, 30, 60, 120, 240, 480, 1440].map((m) => m * MINUTE);
const TIME_RANGES = [
	[0, 15],
	[15, 60],
	[60, 240],
	[240, 480],
	[480, 1440],
].map(([a, b]) => [a * MINUTE, b * MINUTE]);

function duration_input(label, get, set) {
	const $group = $('<span class="es-filter-picker__duration" role="group"></span>').attr(
		"aria-label",
		label
	);
	const part = (name, unit) => {
		const $input = $(
			'<input class="es-filter-picker__segment" inputmode="numeric" autocomplete="off" placeholder="0">'
		).attr("aria-label", `${label} ${name}`);
		const $unit = $(
			'<span class="es-filter-picker__unit ms-0.5 me-2 text-ink-gray-5" aria-hidden="true"></span>'
		);
		$group.append($input, $unit.text(unit));
		return $input;
	};
	const $hours = part(__("hours"), __("h", null, "Hours (Field: Duration)"));
	const $minutes = part(__("minutes"), __("m", null, "Minutes (Field: Duration)"));
	const fit = (input) => (input.style.width = `${Math.max(input.value.length, 1)}ch`);
	$group.fill = () => {
		const s = get();
		const { hours, minutes } = frappe.utils.seconds_to_duration(s, { hide_days: true });
		$hours.val(s == null ? "" : hours);
		$minutes.val(s == null ? "" : minutes);
		fit($hours[0]);
		fit($minutes[0]);
	};
	$hours
		.add($minutes)
		.on("input", function () {
			this.value = this.value.replace(/\D/g, "");
			fit(this);
			const seconds = frappe.utils.duration_to_seconds(
				0,
				cint($hours.val()),
				cint($minutes.val())
			);
			// a box emptied with only zeros left beside it empties the side; a 0 typed stays 0
			set(this.value === "" && !seconds ? null : seconds);
		})
		.on("blur", $group.fill)
		// the 0 filled in beside a typed hour is replaced by what is typed, not added to
		.on("focus", function () {
			setTimeout(
				() => this === document.activeElement && this.value === "0" && this.select()
			);
		});
	$group.on("click", (e) => e.target === $group[0] && $hours.trigger("focus"));
	$group.fill();
	$group.first_input = $hours;
	return $group;
}

function duration(ctx) {
	const { df } = ctx;
	const [rule] = ctx.rules;
	let condition = rule ? condition_of(rule) : "Between";
	const seconds = (v) => (is_blank(v) ? null : cint(v));
	const [from, to] = rule?.[0] === "Between" ? list_of(rule[1]).map(seconds) : [];
	const times = {
		value: rule && !["Between", "is"].includes(rule[0]) ? seconds(rule[1]) : null,
		from: from ?? null,
		to: to ?? null,
	};

	const $root = $('<div class="es-filter-picker es-filter-picker--number"></div>');
	const $box = condition_box(
		{ label: __(df.label, null, df.doctype), options: number_options(df), value: condition },
		(value) => {
			const carried = carried_value(condition, value, times);
			for (const [key, s] of Object.entries(carried || {}))
				times[key] = is_blank(s) ? null : s;
			if (carried) Object.values(inputs).forEach((input) => input.fill());
			condition = value;
			draw();
			save();
		}
	);
	const inputs = {};
	const typed = (key) => (s) => {
		times[key] = s;
		mark_choices($choices);
		later();
	};
	inputs.value = duration_input(
		__(df.label, null, df.doctype),
		() => times.value,
		typed("value")
	);
	inputs.from = duration_input(__("From"), () => times.from, typed("from"));
	inputs.to = duration_input(__("To"), () => times.to, typed("to"));

	const $choices = $(
		'<div class="es-filter-picker__ranges es-filter-picker__times" role="group"></div>'
	);
	const $extra = $('<div class="es-filter-picker__extra"></div>').append($choices);
	$root.append($box, $extra);

	const settle = () => {
		if (condition !== "Between" || times.from == null || times.to == null) return;
		if (times.from <= times.to) return;
		[times.from, times.to] = [times.to, times.from];
		inputs.from.fill();
		inputs.to.fill();
	};
	$box.on("focusout", (e) => {
		if (!$box[0].contains(e.relatedTarget)) settle();
	});
	$box.on("keydown", (e) => {
		if (e.key === "Enter") settle();
	});

	function save() {
		if (is_set_condition(condition)) return ctx.set(set_rule(condition));
		if (condition === "Between") {
			const [from, to] = in_order(times.from, times.to);
			return ctx.set(
				from == null && to == null ? [] : [["Between", [from ?? "", to ?? ""]]]
			);
		}
		ctx.set(times.value == null ? [] : [[condition, times.value]]);
	}
	const later = frappe.utils.debounce(save, 300);

	function draw_choices() {
		const between = condition === "Between";
		$choices.empty().attr("aria-label", between ? __("Common ranges") : __("Common times"));
		const choices = between
			? TIME_RANGES.map(([a, b]) => ({
					label: a ? `${time_text(a)}–${time_text(b)}` : __("Under {0}", [time_text(b)]),
					on: () => times.from === a && times.to === b,
					pick: (on) => Object.assign(times, { from: on ? null : a, to: on ? null : b }),
			  }))
			: TIME_PRESETS.map((s) => ({
					label: time_text(s),
					on: () => times.value === s,
					pick: (on) => (times.value = on ? null : s),
			  }));
		choice_buttons($choices, choices, () => {
			Object.values(inputs).forEach(($input) => $input.fill());
			mark_choices($choices);
			save();
		});
	}

	function draw() {
		$box.children(".es-filter-picker__duration").detach();
		$box.children(".es-filter-picker__box-label").remove();
		show_set_hint($box, df, condition);
		const empty_check = is_set_condition(condition);
		$extra.prop("hidden", empty_check);
		if (empty_check) return;
		$box.append(
			condition === "Between" ? range_boxes(inputs.from, inputs.to) : [inputs.value]
		);
		draw_choices();
	}

	draw();
	focus_soon((condition === "Between" ? inputs.from : inputs.value).first_input[0], ctx);
	$root[0].destroy = later.flush;
	return $root[0];
}

export function text(ctx) {
	const { df } = ctx;
	const [rule] = ctx.rules;
	// a file or a signature is stored as a URL or an image's data: only whether it is there matters
	const file = ["Attach", "Attach Image", "Signature"].includes(df.fieldtype);
	const options = [
		...(file
			? []
			: [
					{ label: __("Like"), value: "like" },
					{ label: __("Not like"), value: "not like" },
					{ label: __("Equals"), value: "=" },
					{ label: __("Not equals"), value: "!=" },
			  ]),
		...set_options(df),
	];
	const large = df.fieldtype === "Data" && frappe.get_meta(ctx.doctype)?.is_large_table;
	let condition =
		ctx.condition || (file ? "is:set" : large || df.fieldtype === "Barcode" ? "=" : "like");
	if (rule) condition = condition_of(rule);
	const $root = $('<div class="es-filter-picker es-filter-picker--text"></div>');
	const $input = input_el({
		placeholder: __("Type to filter"),
		label: __(df.label, null, df.doctype),
		value:
			!rule || rule[0] === "is"
				? ""
				: rule[0].includes("like")
				? strip_like(rule[1])
				: rule[1],
	});
	const save = () => {
		if (is_set_condition(condition)) return ctx.set(set_rule(condition));
		const text = $input.val().trim();
		const like = condition.includes("like");
		ctx.set(text ? [[condition, like ? `%${text}%` : text]] : []);
	};
	const scan = barcode_scanner(df, (code) => {
		$input.val(code);
		save();
	});
	const show_value = (value) => {
		$input.add(scan.$button).prop("hidden", is_set_condition(value));
		if (is_set_condition(value)) scan.stop();
	};
	const $box = condition_box(
		{ label: __(df.label, null, df.doctype), options, value: condition },
		(value) => {
			condition = value;
			show_value(value);
			show_set_hint($box, df, value);
			if (["like", "="].includes(value)) ctx.remember?.(value);
			save();
		}
	);
	const later = frappe.utils.debounce(save, 250);
	$input.on("input", () => later());
	show_value(condition);
	$root.append($box.append($input, scan.$button), scan.$area);
	show_set_hint($box, df, condition);
	if (ctx.hint) $root.append($('<p class="es-filter-picker__hint"></p>').text(ctx.hint));
	focus_soon($input[0], ctx);
	$root[0].destroy = () => {
		scan.stop();
		later.flush();
	};
	return $root[0];
}

export function check(ctx) {
	const [rule] = ctx.rules;
	let value = rule ? cint(rule[1]) : null;
	const $root = $(
		'<div class="es-filter-picker es-filter-picker--check" role="radiogroup"></div>'
	).attr("aria-label", __(ctx.df.label));
	const draw = (focus_index = null) => {
		$root.empty();
		[
			[1, __("Yes")],
			[0, __("No")],
		].forEach(([v, label], index) => {
			// one Tab stop for the pair, on the picked answer, as a radio group has
			const stop = value === v || (value == null && index === 0);
			$('<button type="button" class="es-menu__item" role="radio"></button>')
				.attr({ "aria-checked": value === v ? "true" : "false", tabindex: stop ? 0 : -1 })
				.append(
					'<span class="es-combobox__radio" aria-hidden="true"></span>',
					$('<span class="es-menu__label"></span>').text(label)
				)
				.on("click", () => {
					if (value === v) return;
					value = v;
					ctx.set([["=", value]]);
					draw(index);
				})
				.appendTo($root);
		});
		if (focus_index != null) $root.children().eq(focus_index).trigger("focus");
	};
	draw();
	arrow_keys($root[0], ".es-menu__item");
	$root.on("focusin", ".es-menu__item", (e) => {
		$root.children().attr("tabindex", -1);
		e.currentTarget.setAttribute("tabindex", 0);
	});
	focus_soon($root.children('[tabindex="0"]')[0], ctx);
	return $root[0];
}

export function advanced_notice(ctx, lines, on_edit) {
	const $root = $('<div class="es-filter-picker es-filter-picker--notice"></div>');
	$root.append(
		...lines.map((line) => $('<p class="m-0 text-base text-ink-gray-8"></p>').text(line))
	);
	// one condition on a Datetime is here only for its time of day
	const timed = ctx.df.fieldtype === "Datetime" && ctx.rules.length === 1;
	if (!on_edit) {
		$root.append(
			$('<p class="m-0 text-p-sm text-ink-gray-5"></p>').text(
				__("These conditions can be changed in Advanced filters.")
			)
		);
		return $root[0];
	}
	$root.append(
		$('<p class="m-0 text-p-sm text-ink-gray-5"></p>').text(
			timed
				? __("To filter by a time of day, use Advanced filters.")
				: __("This filter is too detailed to change here. Edit it in Advanced filters.")
		),
		frappe.ui.button({
			label: __("Edit in Advanced filters"),
			icon_right: "arrow-right",
			css_class: "es-filter-picker__forward",
			onclick: on_edit,
		})
	);
	return $root[0];
}
