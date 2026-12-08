import { fill, SETTLE, still } from "./filter_chip.js";
import * as pickers from "./filter_pickers.js";
import { advanced_notice, period_label, scroll_cue } from "./filter_pickers.js";
import {
	can_be_empty,
	duration_text,
	hook_conditions,
	is_blank,
	is_tree,
	kind_of,
	list_of,
	same_field,
	stars_of,
	std_field,
	strip_like,
	value_label,
} from "./filter_utils.js";

frappe.provide("frappe.ui");

/**
 * @typedef {Object} FilterChipsOpts
 * @property {string} doctype The DocType being filtered; Link searches run for it.
 * @property {Object[]} [fields] Quick filters: DocFields, with `doctype` when not the one above.
 * @property {Array[]} [filters] Starting filters: [doctype, fieldname, condition, value].
 * @property {function} [onchange] Called with every filter after a chip changes one.
 * @property {function} [on_advanced] Called with (doctype, fieldname) for a filter the pickers can't show.
 * @property {function} [get_field] (doctype, fieldname) → DocField for a non-quick field; default: meta.
 * @property {Object} [conditions] { key: "=" | "like" } last text match; key: fieldname or "Table.fieldname".
 * @property {function} [on_condition] Called with (key, condition) when that choice changes.
 * @property {function} [onopen] Called with the field when its chip's picker opens.
 * @property {function} [open_picker] Called with the field on click; true means the host showed the picker.
 *
 * A field may also carry `typed: false` (picker for a text field), `get_query` and `counts`.
 */

// one sentence each, so a language keeps its own word order
const WORDS = {
	values: {
		"=": "",
		in: "",
		"!=": () => __("{0} is not {1}"),
		"not in": () => __("{0} is not {1}"),
		"descendants of (inclusive)": "",
		like: "",
		"not like": () => __("{0} is not {1}"),
		is: "",
	},
	date: {
		Between: "",
		Timespan: "",
		is: "",
		"=": () => __("{0} on {1}"),
		"<": () => __("{0} before {1}"),
		">": () => __("{0} after {1}"),
		"<=": () => __("{0} on or before {1}"),
		">=": () => __("{0} on or after {1}"),
	},
	time: {
		Between: "",
		"=": () => __("{0} at {1}"),
		"<": () => __("{0} before {1}"),
		">": () => __("{0} after {1}"),
		"<=": () => __("{0} at or before {1}"),
		">=": () => __("{0} at or after {1}"),
		is: "",
	},
	number: {
		Between: "",
		"=": "",
		"!=": () => __("{0} not equals {1}"),
		">": () => __("{0} more than {1}"),
		"<": () => __("{0} less than {1}"),
		">=": () => __("{0} at least {1}"),
		"<=": () => __("{0} at most {1}"),
		is: "",
	},
	text: {
		like: () => __("{0} contains {1}"),
		"not like": () => __("{0} doesn't contain {1}"),
		"=": "",
		"!=": () => __("{0} not equals {1}"),
		is: "",
	},
	check: { "=": "" },
};
const PLAIN = () => __("{0}: {1}");
const NAMED = () => __("{0} {2} {1}", null, "Filter chip: field, condition, value");

// a condition with no words here reads with its Advanced filters name
let filter_words;
function condition_name(condition) {
	if (!/\p{L}/u.test(condition)) return condition;
	if (!filter_words) {
		filter_words = Object.create(frappe.ui.Filter.prototype);
		filter_words.set_conditions();
	}
	return filter_words.get_condition_label(condition);
}

function picker_conditions(df) {
	let conditions;
	if (is_tree(df)) conditions = ["=", "descendants of (inclusive)", "is"];
	// Tags are held as text, so one tag matches with like
	else if (df.match === "like") conditions = ["like", "not like", "is"];
	// Assigned To and Liked By match a whole member; a "like" rule stays in Advanced filters
	else if (df.match === "member") conditions = ["=", "!=", "in", "not in", "is"];
	else {
		const kind = kind_of(df);
		conditions = Object.keys(WORDS[kind]);
		if (kind === "values") conditions = conditions.filter((c) => !c.includes("like"));
		if (kind === "date") conditions.push(...hook_conditions(df));
	}
	return can_be_empty(df) ? conditions : conditions.filter((c) => c !== "is");
}

const is_contains = (value) => /^%.*%$/.test(String(value));

// a chip shows a person's name, not their email, once the desk has met them
function name_people(users, on_found) {
	pickers.load_people(users).then((found) => found && on_found());
}

// a % the person typed is their own wildcard: "%todo" ends with todo
const like_value = (text) => (String(text).includes("%") ? String(text) : `%${text}%`);
const typed_text = (pattern) => (is_contains(pattern) ? strip_like(pattern) : String(pattern));

const box_holds = (rules) =>
	rules.length === 1 &&
	(rules[0][0] === "=" || (rules[0][0] === "like" && is_contains(rules[0][1])));

// the date picker holds whole days; a time of day is shown as it is and edited in Advanced
function whole_days([condition, value]) {
	if (["Timespan", "is"].includes(condition)) return true;
	if (frappe.boot.additional_filters_config?.[condition]) return true;
	const values = condition === "Between" ? list_of(value) : [value];
	return values.every((v) => is_blank(v) || /^\d{4}-\d{2}-\d{2}$/.test(String(v)));
}

// a Datetime day starts at the user's midnight, sent in the system time zone as stored
const midnight = (day) => frappe.datetime.convert_to_system_tz(`${day} 00:00:00`);
const next_day = (day) => frappe.datetime.add_days(day, 1);
function day_starting(value) {
	const local = frappe.datetime.convert_to_user_tz(value);
	return /^\d{4}-\d{2}-\d{2} 00:00:00/.test(local) ? local.slice(0, 10) : null;
}

/** Server filters have no Between for numbers or open ranges; `from_rules` reads them back. */
function to_rules(df, rules) {
	if (df.fieldtype === "Time") return rules.flatMap(time_rules);
	const kind = kind_of(df);
	if (kind !== "number" && kind !== "date") return rules;
	if (df.fieldtype === "Datetime") return rules.flatMap(datetime_rules);
	return rules.flatMap(([condition, value]) => {
		if (condition !== "Between" || !Array.isArray(value)) return [[condition, value]];
		const [from, to] = value;
		if (kind === "date" && !is_blank(from) && !is_blank(to)) return [[condition, value]];
		return [...(is_blank(from) ? [] : [[">=", from]]), ...(is_blank(to) ? [] : [["<=", to]])];
	});
}

// the server matches a time whole, with its seconds: an end includes its whole minute
const whole_time = (value, end) => {
	const parts = /^(\d{1,2}):(\d{1,2})(?::(\d{1,2}))?$/.exec(value);
	if (!parts) return value;
	return parts
		.slice(1, 4)
		.map((n) => String(n ?? (end ? 59 : 0)).padStart(2, "0"))
		.join(":");
};

// the picker writes :00 and :59; other seconds go to Advanced filters so an edit can't change them
const in_minutes = ([condition, value]) => {
	const fits = (v, end) => {
		const seconds = /^\d{1,2}:\d{1,2}:(\d{1,2})/.exec(String(v ?? ""))?.[1];
		return seconds == null || +seconds === (end ? 59 : 0);
	};
	if (condition !== "Between") return fits(value, ["<=", ">"].includes(condition));
	const [from, to] = list_of(value);
	return fits(from) && fits(to, true);
};

// the picker shows whole minutes; other seconds go to Advanced filters
const in_whole_minutes = ([condition, value]) =>
	condition === "is" || list_of(value).every((v) => Number(v) % 60 === 0);

// a time range is its two ends, as a number's is: the server's Between reads dates
function time_rules([condition, value]) {
	if (condition === "is") return [[condition, value]];
	if (condition !== "Between")
		return [[condition, whole_time(value, ["<=", ">"].includes(condition))]];
	const [from, to] = list_of(value);
	return [
		...(is_blank(from) ? [] : [[">=", whole_time(from)]]),
		...(is_blank(to) ? [] : [["<=", whole_time(to, true)]]),
	];
}

function datetime_rules([condition, value]) {
	if (condition === "Between" && Array.isArray(value)) {
		const [from, to] = value;
		return [
			...(is_blank(from) ? [] : [[">=", midnight(from)]]),
			...(is_blank(to) ? [] : [["<", midnight(next_day(to))]]),
		];
	}
	const day = String(value);
	if (condition === "=")
		return [
			[">=", midnight(day)],
			["<", midnight(next_day(day))],
		];
	if (condition === "<" || condition === ">=") return [[condition, midnight(day)]];
	if (condition === ">") return [[">=", midnight(next_day(day))]];
	if (condition === "<=") return [["<", midnight(next_day(day))]];
	return [[condition, value]];
}

function from_rules(df, rules) {
	const kind = kind_of(df);
	if (kind === "time") {
		const from = rules.find(([condition]) => condition === ">=");
		const to = rules.find(([condition]) => condition === "<=");
		if (rules.length === 2 && from && to && from[1] <= to[1]) {
			return [["Between", [from[1], to[1]]]];
		}
		return rules;
	}
	if (kind !== "number" && kind !== "date") return rules;
	if (df.fieldtype === "Datetime") return datetime_from_rules(rules);
	const from = rules.find(([condition]) => condition === ">=");
	const to = rules.find(([condition]) => condition === "<=");
	if (rules.length === 2 && from && to) {
		// a span that ends before it starts is no range: it stays as two conditions
		const after = kind === "number" ? Number(from[1]) > Number(to[1]) : from[1] > to[1];
		return after ? rules : [["Between", [from[1], to[1]]]];
	}
	return rules;
}

function datetime_from_rules(rules) {
	const from = rules.find(([condition]) => condition === ">=");
	const until = rules.find(([condition]) => condition === "<");
	if (rules.length === 2 && from && until) {
		const [first, after] = [day_starting(from[1]), day_starting(until[1])];
		if (!first || !after) return rules;
		const last = frappe.datetime.add_days(after, -1);
		if (last < first) return rules;
		return first === last ? [["=", first]] : [["Between", [first, last]]];
	}
	if (rules.length !== 1) return rules;
	const [condition, value] = rules[0];
	const day = [">=", "<"].includes(condition) && day_starting(value);
	return day ? [[condition, day]] : rules;
}

const has_time = (value) => / \d{2}:\d{2}/.test(String(value));

// midnight is left out only where it starts a whole day, as day filters are saved
function day_text(value, timed = false, day_start = true) {
	const local =
		timed && has_time(value)
			? frappe.datetime.convert_to_user_tz(value, false)
			: moment(value);
	const day = short_day(local, local.year() !== moment().year());
	const at_midnight = local.format("HH:mm:ss") === "00:00:00";
	const time = timed && has_time(value) && !(at_midnight && day_start);
	return time ? `${day}, ${local.format("HH:mm")}` : day;
}

function range_text(from, to, timed = false) {
	if (!from) return __("until {0}", [day_text(to, timed)]);
	if (!to) return __("from {0}", [day_text(from, timed)]);
	if (timed && [from, to].some(has_time)) {
		return span(day_text(from, true), day_text(to, true));
	}
	const [a, b] = [moment(from), moment(to)];
	if (a.isSame(b, "day")) return day_text(from);
	const year = b.year() === moment().year() ? "" : ` ${b.year()}`;
	if (a.isSame(b, "month")) {
		const month = month_name(b);
		return month_first()
			? `${month} ${span(a.date(), b.date())}${year}`
			: `${span(a.date(), b.date())} ${month}${year}`;
	}
	if (a.isSame(b, "year")) return `${span(short_day(a), short_day(b))}${year}`;
	return span(short_day(a, true), short_day(b, true));
}

const span = (from, to) => __("{0} – {1}", [from, to], "a range of dates");
const month_name = (day) => frappe.ui.form.get_datepicker_locale().monthsShort[day.month()];
const month_first = () => /^m/i.test(frappe.datetime.get_user_date_fmt());

function short_day(day, with_year = false) {
	const date = month_first()
		? `${month_name(day)} ${day.date()}`
		: `${day.date()} ${month_name(day)}`;
	if (!with_year) return date;
	return month_first() ? `${date}, ${day.year()}` : `${date} ${day.year()}`;
}

// short only when nothing is lost; a true minus sign keeps "−₹900 – −₹500" apart
const SHORT_UNITS = { k: 1e3, l: 1e5, cr: 1e7, m: 1e6, b: 1e9 };
function short_money(size, format = get_number_format(frappe.defaults.get_default("currency"))) {
	if (size < 1000) return null;
	const short = frappe.utils
		.shorten_number(size, frappe.sys_defaults.country, 4, 1)
		.replace(" ", "");
	const [, number, unit] = short.match(/^([\d.]+)([a-z]+)$/i) || [];
	const back = unit && Number(number) * (SHORT_UNITS[unit.toLowerCase()] || NaN);
	if (!(Math.abs(back - size) < 0.005)) return null;
	// the currency's decimal mark: "1,5K" where a comma is the decimal
	const { decimal_str } = window.get_number_format_info(format);
	return decimal_str && decimal_str !== "." ? short.replace(".", decimal_str) : short;
}

// `symbol_shown` false when the currency varies by record, as the Advanced rows show it
function money_text(value, exact, symbol_shown = true) {
	const currency = frappe.defaults.get_default("currency");
	const symbol = (symbol_shown && window.get_currency_symbol(currency)) || "";
	const size = Math.abs(value);
	const short = !exact && short_money(size);
	const amount =
		short || format_number(size, get_number_format(currency), size % 1 ? undefined : 0);
	const text = frappe.model.get_value(":Currency", currency, "symbol_on_right")
		? `${amount} ${symbol}`.trim()
		: `${symbol}${amount}`;
	return value < 0 ? `−${text}` : text;
}

function number_text(df, raw, exact = false) {
	const value = Number(raw);
	if (df.fieldtype === "Percent")
		return frappe.form.formatters.Percent(value, df, { only_value: true });
	if (df.fieldtype === "Rating") return `${stars_of(df, value)}★`;
	if (df.fieldtype === "Duration") return duration_text(value);
	if (df.fieldtype === "Currency") return money_text(value, exact, !df.options);
	return format_number(value, null, df.fieldtype === "Int" || value % 1 === 0 ? 0 : undefined);
}

// only "in" and "not in" hold a list; another value keeps its commas ("Acme, Inc.")
const values_of = (condition, value) =>
	["in", "not in"].includes(condition) ? list_of(value) : is_blank(value) ? [] : [value];

function value_text(df, condition, value) {
	const kind = kind_of(df);
	if (kind === "values") {
		const values = condition.includes("like")
			? [strip_like(value)]
			: values_of(condition, value);
		const labels = values.map((v) => value_label(df, v));
		if (labels.length === 2 && condition === "not in") return __("{0} or {1}", labels);
		return labels.join(", ");
	}
	if (kind === "check") return cint(value) ? __("Yes") : __("No");
	if (kind === "time") {
		// seconds the picker doesn't write (:00, :59) show, as they are why it can't edit them
		const shown = (v) => {
			const seconds = String(v).slice(6, 8);
			return String(v).slice(0, ["", "00", "59"].includes(seconds) ? 5 : 8);
		};
		if (condition === "Between") return span(...list_of(value).map(shown));
		return shown(value);
	}
	if (kind === "text") return `“${condition.includes("like") ? strip_like(value) : value}”`;
	if (kind === "date") {
		const timed = df.fieldtype === "Datetime";
		if (condition === "Timespan") return period_label(value);
		if (condition === "Between") return range_text(...list_of(value), timed);
		return day_text(value, timed, [">=", "<"].includes(condition));
	}
	if (condition === "Between") {
		const [from, to] = list_of(value);
		// both ends short or both in full, never "₹1.5K – ₹1,622.97"
		const exact =
			df.fieldtype === "Currency" &&
			[from, to].some(
				(v) => !is_blank(v) && Math.abs(v) >= 1000 && !short_money(Math.abs(v))
			);
		return `${number_text(df, from, exact)} – ${number_text(df, to, exact)}`;
	}
	return number_text(df, value, ["=", "!="].includes(condition));
}

function describe(df, rules) {
	if (!rules.length) return { template: "", value: "" };
	if (rules.length > 1) {
		return { template: __("{0} has {1}"), value: __("{0} conditions", [rules.length]) };
	}
	const [condition, value] = rules[0];
	if (condition === "is") {
		return {
			template: __("{0} is {1}"),
			value: value === "set" ? __("set") : __("not set"),
		};
	}
	const hook = frappe.boot.additional_filters_config?.[condition];
	if (hook) {
		const words = __("{0} in {2} {1}", null, "Filter chip: field, period name, period");
		return { template: fill(words, ["{0}", "{1}", __(hook.label)]), value };
	}
	const kind = kind_of(df);
	// a day can be left out only in Advanced: "not on 27 Sep, 00:00"
	if (kind === "date" && condition === "!=") {
		return { template: __("{0} not on {1}"), value: value_text(df, "=", value) };
	}
	if (kind === "number" && condition === "Between") {
		const [from, to] = list_of(value).concat(["", ""]);
		if (is_blank(to) && !is_blank(from)) return describe(df, [[">=", from]]);
		if (is_blank(from) && !is_blank(to)) return describe(df, [["<=", to]]);
	}
	// only "%Echo%" reads as contains; other % or _ are server wildcards and read as typed
	if (["like", "not like"].includes(condition) && df.match !== "like") {
		const contains = /^%[^%_]*%$/.test(String(value));
		const words = contains
			? { like: __("{0} contains {1}"), "not like": __("{0} doesn't contain {1}") }
			: { like: __("{0} like {1}"), "not like": __("{0} not like {1}") };
		return {
			template: words[condition],
			value: `“${contains ? strip_like(value) : value}”`,
		};
	}
	const word = WORDS[kind][condition];
	if (word === undefined) {
		return {
			template: fill(NAMED(), ["{0}", "{1}", condition_name(condition)]),
			value: list_of(value).join(", "),
		};
	}
	const template = word ? word() : PLAIN();
	const full = value_text(df, condition, value);
	if (condition === "descendants of (inclusive)") {
		return { template, value: __("{0} and below", [full]) };
	}
	const labels =
		kind === "values" ? values_of(condition, value).map((v) => value_label(df, v)) : [];
	if (labels.length > 2 || (labels.length === 2 && condition !== "not in")) {
		return { template, value: labels[0], more: `+${labels.length - 1}`, full };
	}
	return { template, value: full };
}

function ease_width(el, from) {
	const to = el.offsetWidth;
	if (Math.abs(from - to) < 1 || still()) return;
	el.animate(
		[
			{ width: `${from}px`, overflow: "hidden" },
			{ width: `${to}px`, overflow: "hidden" },
		],
		SETTLE
	);
}

function close_gap(gap) {
	if (still() || !gap.isConnected) return gap.remove();
	const bar = getComputedStyle(gap.parentElement);
	// a flex bar adds its gap after the gap too; chips that flow as words carry their own margin
	const end = bar.display.includes("flex") ? `-${bar.columnGap}` : "0px";
	gap.animate(
		[
			{
				width: `${gap.offsetWidth}px`,
				marginInlineEnd: getComputedStyle(gap).marginInlineEnd,
			},
			{ width: "0px", marginInlineEnd: end },
		],
		SETTLE
	).finished.then(
		() => gap.remove(),
		() => gap.remove()
	);
}

const key_of = (doctype, fieldname) => `${doctype}\u0000${fieldname}`;
const on_field = (f, doctype, fieldname) => f[0] === doctype && f[1] === fieldname;

// the filter rows hand values back as text ("0" for 0)
const same_rules = (a, b) => {
	const text = (rules) =>
		JSON.stringify(rules.map(([c, v]) => [c, Array.isArray(v) ? v.map(String) : String(v)]));
	return text(a) === text(b);
};

/** A chip's `page.fields_dict` entry, so list scripts' `get_query`, `get_value()` keep working. */
class ChipBox {
	constructor(chips, df) {
		this.chips = chips;
		this.df = df;
		this.is_filter_chip = true;
	}

	get $wrapper() {
		return this.chips.chip_of(this.df.doctype, this.df.fieldname)?.$wrapper || $();
	}

	get wrapper() {
		return this.$wrapper[0];
	}

	get_value() {
		const [rule] = this.chips.rules_for(this.df);
		if (!rule || !["=", "like", "descendants of (inclusive)"].includes(rule[0])) return "";
		return rule[0] === "like" ? typed_text(rule[1]) : rule[1];
	}

	get_input_value() {
		return this.get_value();
	}

	set_value(value) {
		const df = this.chips.resolved(this.df);
		let condition = "=";
		if (df.typed) condition = this.chips.text_match(df);
		else if (df.condition) condition = df.condition;
		else if (is_tree(df)) condition = "descendants of (inclusive)";
		// a Dynamic Link names one record, also while its type is open (it reads as text then)
		else if (this.df.fieldtype === "Dynamic Link") condition = "=";
		else if (df.match === "like" || kind_of(df) === "text") condition = "like";
		const filter_value = condition === "like" ? like_value(value) : value;
		const empty = is_blank(value) || (df.fieldtype === "Check" && !cint(value));
		const rules = empty ? [] : [[condition, filter_value]];
		const { doctype, fieldname } = this.df;
		// an unchanged value doesn't reload the list, as a form control's doesn't
		if (same_rules(rules, this.chips.rules_of(doctype, fieldname))) return Promise.resolve();
		return Promise.resolve(this.chips.set_rules(doctype, fieldname, rules));
	}

	set_input(value) {
		return this.set_value(value);
	}

	set_options() {
		this.chips.render();
	}

	toggle(show) {
		this.$wrapper.prop("hidden", !show);
	}

	get value() {
		return this.get_value();
	}

	refresh() {
		this.chips.render();
		this.toggle(!this.df.hidden);
	}
}

/** The host sends outside changes to `set_filters()` and hears the bar's via `onchange`. */
frappe.ui.FilterChips = class FilterChips {
	/** @param {FilterChipsOpts} opts */
	constructor(opts = {}) {
		this.opts = opts;
		this.doctype = opts.doctype;
		this.fields = (opts.fields || []).map((df) => ({
			typed: kind_of(df) === "text" && df.fieldtype !== "Dynamic Link",
			...df,
			doctype: df.doctype || opts.doctype,
		}));
		this.filters = (opts.filters || []).map((f) => f.slice(0, 4));
		this.chips = new Map();
		this.extra_keys = [];
		this.open_key = null;
		this.listeners = [];
		this.boxes = new Map();
		this.last_picked = new Map();
		this.$wrapper = $('<div class="es-filter-chips" role="group"></div>').attr(
			"aria-label",
			__("Filters")
		);
		this.$wrapper.data("es-filter-chips", this);
		this.cue = scroll_cue(this.$wrapper[0]);
		this.resize_observer = new ResizeObserver(this.cue);
		this.resize_observer.observe(this.$wrapper[0]);
		this.render();
	}

	/** `draw_later`: the filters change now, the bar redraws once they stop changing. */
	set_filters(filters, { draw_later = false } = {}) {
		const next = (filters || []).map((f) => f.slice(0, 4));
		// the rows hand back what the chips just set: nothing to redraw
		const text = (list) => JSON.stringify(list.map((f) => [...f.slice(0, 3), String(f[3])]));
		if (text(next) === text(this.filters)) return;
		this.filters = next;
		if (draw_later) {
			// a list clears its filters, then sets them from a link: only the end is drawn
			this.draw_soon ??= frappe.utils.debounce(() => this.draw_outside_change(), 80);
			return this.draw_soon();
		}
		this.draw_outside_change();
	}

	// outside changes close gaps at once; only a click in the bar keeps chips under the pointer
	draw_outside_change() {
		if (this.gone) return;
		const holding = this.holding;
		this.holding = false;
		this.render();
		this.holding = holding;
	}

	get_filters() {
		return this.filters.map((f) => f.slice());
	}

	rules_of(doctype, fieldname) {
		return this.filters
			.filter((f) => on_field(f, doctype, fieldname))
			.map((f) => [f[2], f[3]]);
	}

	rules_for(df) {
		const stored = this.rules_of(df.doctype, df.fieldname);
		// keep the words the user picked ("after 5 Nov") while the filter is still theirs
		const picked = this.last_picked.get(key_of(df.doctype, df.fieldname));
		if (picked && same_rules(to_rules(df, picked), stored)) return picked;
		return from_rules(df, stored);
	}

	chip_of(doctype, fieldname) {
		return this.chips.get(key_of(doctype, fieldname));
	}

	set_rules(doctype, fieldname, rules) {
		if (this.gone) return;
		const mine = (f) => on_field(f, doctype, fieldname);
		const at = this.filters.findIndex(mine);
		const rest = this.filters.filter((f) => !mine(f));
		const added = rules.map(([condition, value]) => [doctype, fieldname, condition, value]);
		rest.splice(at === -1 ? rest.length : at, 0, ...added);
		this.filters = rest;
		this.render();
		return this.opts.onchange?.(this.get_filters());
	}

	box_of(doctype, fieldname) {
		const key = key_of(doctype, fieldname);
		if (!this.boxes.has(key)) {
			const df = this.field_of(doctype, fieldname);
			if (!df) return null;
			this.boxes.set(key, new ChipBox(this, df));
		}
		return this.boxes.get(key);
	}

	/** A Dynamic Link picks from the DocType its sibling's filter names. */
	resolved(df) {
		if (df.fieldtype !== "Dynamic Link") return df;
		const [rule] = this.rules_of(df.doctype, df.options);
		if (rule?.[0] === "=" && rule[1]) return { ...df, fieldtype: "Link", options: rule[1] };
		return { ...df, fieldtype: "Data" };
	}

	field_of(doctype, fieldname) {
		const quick = this.fields.find((df) => same_field(df, { doctype, fieldname }));
		if (quick) return quick;
		const df = this.opts.get_field
			? this.opts.get_field(doctype, fieldname)
			: frappe.meta.get_docfield(doctype, fieldname) || std_field(doctype, fieldname);
		if (!df) return null;
		const label = __(df.label, null, doctype);
		if (doctype === this.doctype) return { ...df, doctype, label };
		return { ...df, doctype, label: `${label} (${this.table_label(doctype)})` };
	}

	/** Equals or Like for a typed chip: its rule, the user's last pick, the list's config, then the table size. */
	text_match(df) {
		const { doctype, fieldname } = df;
		const [rule] = this.rules_of(doctype, fieldname);
		if (rule?.[0] === "=" || rule?.[0] === "like") return rule[0];
		const picked = this.opts.conditions?.[this.condition_key(doctype, fieldname)];
		if (picked) return picked === "=" ? "=" : "like";
		if (df.condition === "=" || df.condition === "like") return df.condition;
		// a big table matches a whole value, as its Filter panel and rows do
		const large = df.fieldtype === "Data" && frappe.get_meta(doctype)?.is_large_table;
		return large ? "=" : "like";
	}

	condition_key(doctype, fieldname) {
		return doctype === this.doctype ? fieldname : `${doctype}.${fieldname}`;
	}

	table_label(child) {
		const tables = frappe.meta
			.get_table_fields(this.doctype)
			.filter((df) => df.options === child);
		return tables.length === 1 && tables[0].label ? __(tables[0].label) : __(child);
	}

	// redraw after the press: a chip moved from under the pointer would lose the click
	hold_for_press() {
		if (this.held) return;
		this.held = true;
		const release = () => {
			if (!this.held) return;
			this.held = false;
			document.removeEventListener("click", release, true);
			this.render();
		};
		document.addEventListener("click", release, true);
		setTimeout(release, 500);
	}

	render() {
		// a late answer (a person's name) finds the bar gone
		if (this.held || this.gone) return;
		const quick = this.fields.map((df) => key_of(df.doctype, df.fieldname));
		const filtered = this.filters.map((f) => key_of(f[0], f[1]));
		this.extra_keys = [
			...this.extra_keys.filter((k) => filtered.includes(k) || k === this.open_key),
			...filtered.filter((k) => !quick.includes(k)),
		].filter((k, i, all) => !quick.includes(k) && all.indexOf(k) === i);

		let wanted = [...quick, ...this.extra_keys];
		// packed rows keep their order; a chip new since then goes at the end
		if (this.packed_order) {
			const packed = this.packed_order.filter((k) => wanted.includes(k));
			wanted = [...packed, ...wanted.filter((k) => !packed.includes(k))];
		}
		let refocus = null;
		for (const [key, chip] of this.chips) {
			if (!wanted.includes(key)) {
				if (chip.$wrapper[0].contains(document.activeElement)) {
					refocus = [...this.chips.keys()].indexOf(key);
				}
				this.leave_gap(chip);
				chip.destroy();
				this.chips.delete(key);
			}
		}
		const bar = this.$wrapper[0];
		let position = 0;
		for (const key of wanted) {
			const [doctype, fieldname] = key.split("\u0000");
			let chip = this.chips.get(key);
			if (!chip) {
				const df = this.field_of(doctype, fieldname);
				if (!df) continue;
				chip = this.make_chip(df);
				this.chips.set(key, chip);
			}
			const df = this.resolved(chip.df);
			const rules = this.rules_for(chip.df);
			// a typed box holds one "contains" or "is" text; any other filter locks it
			const locked = Boolean(df.typed && rules.length && !box_holds(rules));
			const words = describe(df, rules);
			// a chip being cleared is never held; a page load or applied filter changes a chip at once
			const box = chip.$wrapper[0];
			const clearing = Boolean(
				!chip.$input && box.isConnected && chip.value && !rules.length
			);
			const from = clearing ? box.offsetWidth : 0;
			if (clearing) box.style.minWidth = "";
			// the phone ID box sits outside the bar, in a row that can't grow
			else if (this.holding && box.parentElement === bar) chip.hold_width();
			chip.set({ more: "", full: "", ...words, locked });
			if (clearing) ease_width(box, from);
			if (df.fieldtype === "Link" && df.options === "User") {
				name_people(
					rules.flatMap(([condition, value]) =>
						values_of(condition, value).map(strip_like)
					),
					() => this.render()
				);
			}
			// a chip only moves when it is out of place: moving a focused one drops its focus
			const el = chip.$wrapper[0];
			if (el.parentElement && el.parentElement !== bar) continue;
			const placed = [...bar.children].filter((c) => !c.matches(".es-filter-chips__gap"));
			if (placed[position] !== el) bar.insertBefore(el, placed[position] || null);
			position++;
		}
		if (refocus !== null) {
			const left = [...this.chips.values()];
			left[Math.min(refocus, left.length - 1)]?.focus();
		}
		this.cue();
		this.listeners.forEach((fn) => fn());
	}

	/**
	 * Fills each row: a chip that doesn't fit the room left waits, and the first later one that does
	 * takes it. `room(line)` is a row's width. Moves chips only here, not as values change.
	 */
	pack(room) {
		const bar = this.$wrapper[0];
		// moving a chip being used drops its focus
		if (this.open_key || bar.contains(document.activeElement)) return;
		const keys = [...this.chips.keys()];
		const first = this.chips.values().next().value?.$wrapper[0];
		if (!first) return;
		const gap = parseFloat(getComputedStyle(first).marginInlineEnd) || 0;
		// chips added from the panel, and hidden ones, stay at the end, where they appeared
		const last = keys.filter(
			(k) => this.extra_keys.includes(k) || this.chips.get(k).$wrapper[0].hidden
		);
		const packed = keys.filter((k) => !last.includes(k));
		// without values, so the filters set before a reload don't change the order
		const widths = new Map(packed.map((k) => [k, this.chips.get(k).empty_width() + gap]));
		const width = (k) => widths.get(k);
		if (!packed.every((k) => width(k) > gap)) return;
		const id = packed.find((k) => k === key_of(this.doctype, "name"));
		const left = packed.filter((k) => k !== id);
		const order = id ? [id] : [];
		// the ID box stays first, below the buttons when it doesn't fit beside them
		const id_line = id && width(id) > room(0) ? 1 : 0;
		for (let line = id_line; left.length; line++) {
			let free = room(line) - (line === id_line && id ? width(id) : 0);
			let i = left.findIndex((k) => width(k) <= free);
			// the row beside the buttons can stay empty
			if (i < 0 && line === 0) continue;
			// a chip wider than a whole row still starts one
			if (i < 0) i = 0;
			do {
				free -= width(left[i]);
				order.push(left.splice(i, 1)[0]);
				i = left.findIndex((k) => width(k) <= free);
			} while (i >= 0);
		}
		order.push(...last);
		if (order.join() === keys.join() && !this.packed_order) return;
		this.packed_order = order;
		this.render();
	}

	on_render(fn) {
		this.listeners.push(fn);
	}

	off_render(fn) {
		this.listeners = this.listeners.filter((listener) => listener !== fn);
	}

	make_chip(df) {
		const { doctype, fieldname } = df;
		const key = key_of(doctype, fieldname);
		const label = __(df.label, null, df.doctype);
		let chip;
		const popup = {
			content: () =>
				(this.picker = this.picker_for(df, {
					on_advanced: () => {
						chip.close();
						this.opts.on_advanced?.(doctype, fieldname);
					},
				})),
			popover_class: `es-filter-picker-panel es-filter-picker-panel--${kind_of(df)}`,
			onpress: () => this.opts.open_picker?.(df) !== true,
			onopen: () => {
				this.open_key = key;
				this.opts.onopen?.(df);
			},
			onclose: (chip, reason) => {
				if (reason === "outside") this.hold_for_press();
				this.picker?.destroy?.();
				this.picker = null;
				this.open_key = null;
				this.render();
			},
		};
		if (df.typed) {
			const key = this.condition_key(doctype, fieldname);
			const match = () => this.text_match(df);
			const write = (text, condition) => {
				const rule = condition === "=" ? ["=", text] : ["like", like_value(text)];
				this.set_rules(doctype, fieldname, text ? to_rules(df, [rule]) : []);
			};
			chip = new frappe.ui.FilterChip({
				label,
				...popup,
				input: {
					onchange: (text) => write(text, match()),
					match: {
						value: match,
						onchange: (condition) => {
							if (this.opts.conditions) this.opts.conditions[key] = condition;
							this.opts.on_condition?.(key, condition);
							const text = chip.$input.val().trim();
							if (text) write(text, condition);
						},
					},
				},
			});
			chip.set = ({ template, value, locked } = {}) => {
				const [rule] = this.rules_of(doctype, fieldname);
				const typed = !rule
					? ""
					: rule[0].includes("like")
					? strip_like(rule[1])
					: rule[1];
				const words = fill(template || PLAIN(), ["", value]).trim();
				frappe.ui.FilterChip.prototype.set.call(chip, {
					value: locked ? words.replace(/^:\s*/, "") : typed,
					locked,
				});
			};
		} else {
			chip = new frappe.ui.FilterChip({
				label,
				...popup,
				onremove: () => this.set_rules(doctype, fieldname, []),
			});
		}
		chip.df = df;
		return chip;
	}

	fits(doctype, fieldname) {
		const field = this.field_of(doctype, fieldname);
		if (!field) return false;
		const df = this.resolved(field);
		const rules = this.rules_for(df);
		if (df.fieldtype === "Datetime" && !rules.every(whole_days)) return false;
		if (df.fieldtype === "Time" && !rules.every(in_minutes)) return false;
		if (df.fieldtype === "Duration" && !rules.every(in_whole_minutes)) return false;
		// the pickers write "contains" as "%text%"; "Echo%" would be rewritten on the first edit
		const pattern = ([c, v]) => !c.includes("like") || df.match === "like" || is_contains(v);
		return (
			rules.length <= 1 &&
			rules.every(([c]) => picker_conditions(df).includes(c)) &&
			rules.every(pattern)
		);
	}

	words_of(df, rules) {
		return rules.map((rule) => {
			const { template, value, full = value } = describe(df, [rule]);
			return fill(template, [__(df.label, null, df.doctype), full]);
		});
	}

	/** `hint` is a gray line under the box; `clear` false drops a value list's own Clear. */
	picker_for(given, { on_advanced, hint = "", autofocus = true, clear = true } = {}) {
		const { doctype, fieldname } = given;
		// the bar's own field wins, so a panel picks as the chip does (the ID box is typed);
		// a box's field holds the options a list script set on it
		const field =
			this.boxes.get(key_of(doctype, fieldname))?.df ||
			this.field_of(doctype, fieldname) ||
			given;
		const df = this.resolved(field);
		const rules = this.rules_for(df);
		const peer = field.fieldtype === "Dynamic Link" && df.fieldtype === "Data";
		const peer_label = peer && (this.field_of(doctype, df.options)?.label || df.options);
		const peer_hint = !peer
			? hint
			: this.rules_of(doctype, df.options).length
			? __("Pick one {0} to pick from a list", [peer_label])
			: __("Filter {0} first to pick from a list", [peer_label]);
		const ctx = {
			df,
			doctype: this.doctype,
			rules,
			set: (next) => {
				this.last_picked.set(key_of(doctype, fieldname), next);
				this.set_rules(doctype, fieldname, to_rules(df, next));
			},
			get_query: this.boxes.get(key_of(doctype, fieldname))?.get_query || df.get_query,
			others: this.filters.filter((f) => !on_field(f, doctype, fieldname)),
			// a list's custom_filter_configs can set the condition a field starts with
			condition:
				this.opts.conditions?.[this.condition_key(doctype, fieldname)] || df.condition,
			remember: (condition) =>
				this.opts.on_condition?.(this.condition_key(doctype, fieldname), condition),
			hint: peer_hint,
			autofocus,
			clear,
		};
		if (this.fits(doctype, fieldname)) return pickers[kind_of(df)](ctx);
		return advanced_notice(ctx, this.words_of(df, rules), on_advanced);
	}

	/** Keep shrinking chips' widths so nothing moves under the pointer. */
	hold_widths(on) {
		this.holding = on;
		if (on) return;
		for (const chip of this.chips.values()) chip.release_width();
		this.$wrapper.children(".es-filter-chips__gap").each((i, gap) => close_gap(gap));
	}

	leave_gap(chip) {
		const el = chip.$wrapper[0];
		if (!el.isConnected || !el.offsetWidth || still()) return;
		const ghost = el.cloneNode(true);
		ghost.inert = true;
		const gap = $('<span class="es-filter-chips__gap" aria-hidden="true"></span>')
			.css("width", el.offsetWidth)
			.append(ghost)
			.insertBefore(el)[0];
		ghost.animate([{ opacity: 1 }, { opacity: 0 }], { ...SETTLE, fill: "forwards" });
		close_gap(gap);
	}

	close() {
		this.chips.get(this.open_key)?.close();
	}

	destroy() {
		this.gone = true;
		this.resize_observer?.disconnect();
		this.picker?.destroy?.();
		for (const chip of this.chips.values()) chip.destroy();
		this.chips.clear();
		this.$wrapper.remove();
	}
};

/** Returns the bar; the instance is on `.data("es-filter-chips")`. */
frappe.ui.filter_chips = function (opts = {}) {
	return new frappe.ui.FilterChips(opts).$wrapper;
};

export default frappe.ui.FilterChips;
