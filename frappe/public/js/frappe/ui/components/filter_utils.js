import { touch_screen } from "./utils.js";

const KINDS = {
	Check: "check",
	Date: "date",
	Datetime: "date",
	Time: "time",
	Currency: "number",
	Float: "number",
	Int: "number",
	Percent: "number",
	Rating: "number",
	Duration: "number",
	Select: "values",
	Link: "values",
	Autocomplete: "values",
};

/** A phone held either way: touch, and a screen whose short side is under 600px. */
export const touch_phone = () => touch_screen() && Math.min(screen.width, screen.height) < 600;

export const icon = (name) => frappe.utils.icon(name, "sm", "", "", "", true);

export function kind_of(df) {
	// an Autocomplete whose options a script fills has none to list
	if (df.fieldtype === "Autocomplete" && !String(df.options || "").trim()) return "text";
	return KINDS[df.fieldtype] || "text";
}

export const scale_of = (df) => (df.fieldtype === "Rating" ? cint(df.options) || 5 : 1);

export function stars_of(df, value) {
	return Math.round(value * scale_of(df) * 2) / 2;
}

/** The Rating column keeps the share to 2 decimals (3 of 7 is 0.43). */
export function rating_of(df, stars) {
	const most = scale_of(df);
	const picked = Math.round(Math.min(Math.max(stars, 0), most) * 2) / 2;
	return Math.round((picked / most) * 100) / 100;
}

/** A tree record stands for its whole branch; the server can't look under a Dynamic Link's. */
export function is_tree(df) {
	return df.fieldtype === "Link" && !df.dynamic && frappe.boot.treeviews.includes(df.options);
}

/** Conditions apps add through the `filters_config` hook, e.g. Fiscal Year. */
export function hook_conditions(df) {
	const config = frappe.boot.additional_filters_config || {};
	return Object.keys(config).filter((key) =>
		config[key].valid_for_fieldtypes?.includes(df.fieldtype)
	);
}

/** Standard fields are always filled, except the lists kept in text. */
export function can_be_empty(df) {
	return Boolean(df.match) || frappe.model.is_non_std_field(df.fieldname);
}

export const strip_like = (value) => String(value).replace(/^%|%$/g, "");
export const is_blank = (value) => value === "" || value == null;

export function list_of(value) {
	if (Array.isArray(value)) return value;
	if (is_blank(value)) return [];
	return String(value)
		.split(",")
		.map((v) => v.trim())
		.filter(Boolean);
}

// the form's Scan Barcode box only fills other fields; Advanced filters still reach it
export const is_scan_helper = (df) => df.fieldtype === "Data" && df.options === "Barcode";

export const can_have_chip = (list_view, df) =>
	!is_scan_helper(df) &&
	// the server can't filter by these
	!df.is_virtual &&
	df.fieldtype !== "Password" &&
	!list_view.hidden_chip_fields?.includes(df.fieldname) &&
	frappe.perm.has_perm(list_view.doctype, df.permlevel);

export function value_label(df, value) {
	if (is_blank(value)) return __("No value");
	if (Array.isArray(df.options)) {
		const option = df.options.find((o) => String(o.value ?? o) === String(value));
		if (option) return option.label ?? __(option);
	}
	if (df.fieldtype === "Select" || df.fieldtype === "Autocomplete")
		return __(value, null, df.doctype);
	if (df.fieldtype === "Link" && df.options === "User") {
		if (value === frappe.session.user) return __("Me");
		return frappe.utils.get_link_title("User", value) || frappe.user.full_name(value);
	}
	if (df.fieldtype === "Link") return frappe.utils.get_link_title(df.options, value) || value;
	return String(value);
}

// the desk shows no time as nothing; a filter's 0 reads as 0
export function duration_text(seconds) {
	return Number(seconds) ? frappe.utils.get_formatted_duration(seconds) : "0";
}

export const same_field = (a, b) =>
	a && b && a.doctype === b.doctype && a.fieldname === b.fieldname;

// Document Status picks by name, not by number
export function std_field(doctype, fieldname) {
	if (fieldname === "docstatus") {
		return {
			fieldname,
			label: __("Document Status"),
			fieldtype: "Select",
			options: [
				{ value: 0, label: __("Draft") },
				{ value: 1, label: __("Submitted") },
				{ value: 2, label: __("Cancelled") },
			],
		};
	}
	const found = frappe.model.std_fields.find((d) => d.fieldname === fieldname);
	if (!found) return undefined;
	const df = { ...found, icon: STD_ICONS[fieldname] };
	if (LISTED_IN_TEXT[fieldname]) {
		const options = LISTED_IN_TEXT[fieldname];
		const match = fieldname === "_user_tags" ? "like" : "member";
		return { ...df, label: __(df.label), fieldtype: "Link", options, match };
	}
	return { ...df, label: __(df.label), options: fieldname === "name" ? doctype : df.options };
}

const STD_ICONS = {
	name: "hash",
	_assign: "user-check",
	owner: "user-plus",
	creation: "calendar-plus",
	modified_by: "user-pen",
	modified: "calendar-clock",
	_liked_by: "heart",
	_user_tags: "tag",
};

// Assigned To and Liked By keep users, Tags keeps tags, as a list in one text column
const LISTED_IN_TEXT = { _assign: "User", _liked_by: "User", _user_tags: "Tag" };
export const GROUP_BY_KEYS = { owner: "owner", assigned_to: "_assign", tags: "_user_tags" };
