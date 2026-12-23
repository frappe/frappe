import { is_printable_docfield } from "../fieldtypes";
import { get_table_columns } from "../utils";
import { fields, zones } from "../layout";

const UNBOUND_FIELDTYPES = new Set([
	"Barcode",
	"Divider",
	"Field Template",
	"HTML",
	"Image",
	"Linked Field",
	"Spacer",
	"Static Text",
	"Typst",
]);

export function apply_edits(format, edits) {
	if (!Array.isArray(edits) || !edits.length) throw new Error("edits must be a list.");
	for (const edit of edits) apply_edit(format, edit);
	check_layout(format.layout);
	return format;
}

function apply_edit(format, edit) {
	const path = String(edit?.path || "");
	const keys = path.split(".");
	const last = keys.pop();
	let target = format;
	for (const key of keys) {
		target = Object.hasOwn(target, key) ? target[key] : null;
		if (!target || typeof target !== "object") throw new Error(`${path} does not exist.`);
	}
	if (target === format && !Object.hasOwn(format, last)) {
		throw new Error(
			`${path} can't be changed. Use one of: ${Object.keys(format).join(", ")}.`
		);
	}

	const is_list = Array.isArray(target);
	const index = Number(last);
	const end =
		is_list && ("insert" in edit || "value" in edit) ? target.length : target.length - 1;
	if (is_list && !(Number.isInteger(index) && index >= 0 && index <= end)) {
		throw new Error(`${path} does not exist.`);
	}

	if ("insert" in edit) {
		if (!is_list)
			throw new Error(`${path} is not a place in a list, so nothing can go before it.`);
		target.splice(index, 0, parse_object(edit.insert));
	} else if (edit.remove || edit.value === null) {
		if (target === format) throw new Error(`${path} can't be removed.`);
		if (is_list) target.splice(index, 1);
		else delete target[last];
	} else if ("value" in edit) {
		target[last] = path === "layout" ? parse_object(edit.value) : edit.value;
	} else {
		throw new Error(`The edit of ${path} needs value, insert or remove.`);
	}
}

function parse_object(value) {
	if (typeof value !== "string") return value;
	try {
		return JSON.parse(value);
	} catch {
		throw new Error("The new content is not valid JSON.");
	}
}

function check_layout(layout) {
	if (!Array.isArray(layout?.sections)) throw new Error("layout.sections must be a list.");
	for (const zone of zones(layout)) {
		if (!Array.isArray(zone.columns)) throw new Error("Every section needs a columns list.");
		for (const column of zone.columns) {
			if (!Array.isArray(column?.fields))
				throw new Error("Every column needs a fields list.");
			for (const df of column.fields) {
				if (!df?.fieldtype || !df.fieldname)
					throw new Error("Every block needs a fieldtype and a fieldname.");
			}
		}
	}
}

export function add_default_columns(layout, meta) {
	for (const zone of zones(layout)) {
		for (const df of fields(zone)) {
			if (df.fieldtype !== "Table") continue;
			df.options ||= meta.fields.find((f) => f.fieldname === df.fieldname)?.options;
			if (df.options && !Array.isArray(df.table_columns))
				df.table_columns = get_table_columns(df);
		}
	}
}

export function unknown_fields(layout, meta) {
	const missing = new Set();
	const check = (parent, names) => {
		const known = new Set([
			"name",
			...frappe.model.std_fields.map((df) => df.fieldname),
			...parent.fields.map((df) => df.fieldname),
		]);
		names
			.filter((name) => name && !known.has(name))
			.forEach((name) => {
				missing.add(`${parent.name}: ${name}`);
			});
	};
	for (const zone of zones(layout)) {
		for (const df of fields(zone)) {
			if (df.fieldtype === "Repeater") check(meta, [df.source]);
			else if (!UNBOUND_FIELDTYPES.has(df.fieldtype)) check(meta, [df.fieldname]);
			if (df.fieldtype !== "Table" || !df.options) continue;
			const columns = (df.table_columns || []).filter((c) => c.fieldtype !== "Blank");
			check(
				frappe.get_meta(df.options),
				columns.flatMap((c) => [c, ...(c.merged_fields || [])]).map((c) => c.fieldname)
			);
		}
	}
	return [...missing];
}

export const printable_tables = (meta) =>
	meta.fields.filter(
		(df) => df.fieldtype === "Table" && is_printable_docfield(df) && !df.print_hide
	);
