export function linked_target(df, meta, doc) {
	const [link_fieldname, fieldname] = (df.link_path || "").split(".");
	if (!fieldname) return null;
	const link_df = (meta?.fields || []).find(
		(f) => f.fieldname === link_fieldname && f.fieldtype === "Link"
	);
	const name = doc?.[link_fieldname];
	if (!link_df?.options || !name) return null;
	return {
		doctype: link_df.options,
		name,
		fieldname,
		key: `${link_df.options}:${name}:${fieldname}`,
	};
}

// frappe.format has no plain text for these; the print shows the stored value
const UNFORMATTED_FIELDTYPES = ["Check", "Rating"];

export function format_linked_value(value, target, doc) {
	const df = frappe.meta.get_docfield(target.doctype, target.fieldname);
	if (value == null || value === "" || UNFORMATTED_FIELDTYPES.includes(df?.fieldtype)) {
		return cstr(value);
	}
	return cstr(frappe.format(value, df, { only_value: true, always_show_decimals: true }, doc));
}
