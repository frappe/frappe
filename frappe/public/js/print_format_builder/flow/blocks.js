import { zone_of } from "../layout";
import { is_qr_barcode_options } from "../utils";

const live = (list) => (list || []).filter((item) => item && !item.remove);

export function list_blocks(layout, doctype) {
	const found = [];
	const add_zone = (zone, path, place) => {
		if (!zone) return;
		found.push({ node: zone, path, name: zone.label || place, label: zone_text(zone, place) });
		(zone.columns || []).forEach((column, c) => {
			live(column.fields).forEach((df, f) => {
				const name = block_name(df, doctype);
				const spot = __("{0}, column {1}, block {2}", [place, c + 1, f + 1]);
				const block_path = `${path}.columns.${c}.fields.${f}`;
				found.push({ node: df, path: block_path, name, label: `${name} (${spot})` });
			});
		});
	};
	add_zone(layout.header, "layout.header", __("Header"));
	live(layout.sections).forEach((section, i) => {
		add_zone(section, `layout.sections.${i}`, __("Section {0}", [i + 1]));
	});
	add_zone(layout.footer, "layout.footer", __("Footer"));
	return found;
}

const zone_text = (zone, place) => (zone.label ? `${zone.label} (${place})` : place);

function block_name(df, doctype) {
	if (df.fieldtype === "Static Text")
		return shorten(with_labels(df.text, doctype)) || __("Text");
	if (df.fieldtype === "Barcode")
		return df.barcode_format === "QR" || is_qr_barcode_options(df.options)
			? __("QR Code")
			: __("Barcode");
	if (df.custom) return df.label || __(df.fieldtype);
	return df.label || frappe.meta.get_label(doctype, df.fieldname) || df.fieldname;
}

const with_labels = (text, doctype) =>
	String(text || "").replace(/{(\w+)}/g, (tag, fieldname) =>
		frappe.meta.has_field(doctype, fieldname) ? frappe.meta.get_label(doctype, fieldname) : tag
	);

function shorten(text) {
	const line = String(text || "")
		.trim()
		.split("\n")[0];
	return line.length > 30 ? `${line.slice(0, 30)}…` : line;
}

export const is_zone = (layout, node) =>
	Boolean(zone_of(layout, node)) || (layout.sections || []).includes(node);
