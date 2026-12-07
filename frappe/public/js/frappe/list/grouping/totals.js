/** The field that holds each document's own currency for the amount `df`; null for an amount in one currency. */
export function get_currency_field(doctype, df) {
	const own = df.fieldtype === "Currency" && frappe.meta.has_field(doctype, df.options);
	return own ? df.options : null;
}

/** A label without a currency note at its end: "Net Total (Company Currency)" gives "Net Total". */
export function strip_currency(label) {
	return (label || "").replace(/\s*\([^)]*currency[^)]*\)\s*$/i, "");
}

/** The company-currency field with `df`'s label, when it is in one currency for every row; else `df`. */
export function get_total_field(doctype, df, filters = []) {
	if (!get_currency_field(doctype, df)) return df;
	const label = (f) => strip_currency(f.label);
	const twin = frappe
		.get_meta(doctype)
		.fields.find(
			(f) =>
				f.fieldtype === "Currency" &&
				f.options?.includes(":") &&
				label(f) === label(df) &&
				frappe.views.ListView.can_read_field(doctype, f)
		);
	if (!twin) return df;
	const one_currency = filtered_value(twin, filters) || currencies_of(twin).size <= 1;
	return one_currency ? twin : df;
}

/** The column groups rank by: the first with a total, or none when it is in many currencies (rupees and dollars don't compare). */
export function get_ranked_field(doctype, dfs, totals, filters = []) {
	const df = dfs.find((df) => totals[df.fieldname]);
	if (df && !get_currency_field(doctype, get_total_field(doctype, df, filters))) return df;
}

/** For options like "Company:company:default_currency": the list's one company, else the user's default. */
export function get_currency_doc(df, filters = []) {
	const link = (df.options || "").split(":")[1];
	if (!link) return {};
	return { [link]: filtered_value(df, filters) || frappe.defaults.get_user_default(link) };
}

function filtered_value(df, filters) {
	const link = (df.options || "").split(":")[1];
	return link && filters.find((filter) => filter[1] === link && filter[2] === "=")?.[3];
}

/** The currencies known for options like "Company:company:default_currency", from where `get_field_currency` reads them. */
function currencies_of(df) {
	const [doctype, , fieldname] = df.options.split(":");
	const docs = [locals[doctype], locals[`:${doctype}`]].flatMap((docs) =>
		Object.values(docs || {})
	);
	return new Set(docs.map((doc) => doc[fieldname]).filter(Boolean));
}
