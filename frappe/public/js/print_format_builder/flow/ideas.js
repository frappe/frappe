import { is_image } from "../fieldtypes";
import { fields, zones } from "../layout";
import { is_zone } from "./blocks";
import { printable_tables } from "./edits";

const MAX_IDEAS = 4;
const MANY_BLOCKS = 25;

const all_blocks = (layout) => [...zones(layout)].flatMap((zone) => [...fields(zone)]);
const cells = (table) =>
	(table?.table_columns || []).flatMap((column) => [column, ...(column.merged_fields || [])]);

function row_image(table) {
	if (!table?.options) return null;
	return frappe
		.get_meta(table.options)
		.fields.find((df) => ["Attach Image", "Image"].includes(df.fieldtype));
}

const lacks_photos = (table) => Boolean(row_image(table)) && !cells(table).some(is_image);

export function format_ideas({ meta, layout, print_format, preview_doc }) {
	const blocks = all_blocks(layout);
	const printed = new Set(blocks.map((df) => df.fieldname));
	const text = JSON.stringify(layout);
	const field = (test) => meta.fields.find((df) => !df.hidden && test(df));
	const has_value = (df) => !preview_doc || Boolean(preview_doc[df.fieldname]);
	const title = __(meta.name);

	const table = printable_tables(meta)[0];
	const on_page = table && blocks.find((df) => df.fieldname === table.fieldname);
	const in_words = field((df) => /in_words$/.test(df.fieldname));
	const photo = !meta.is_submittable && meta.image_field;

	const ideas = [
		photo
			? __("Design a card for this {0} with the photo and a QR code", [title])
			: in_words && !has_quantities(table)
			? __("Design a one page {0} where the amount stands out", [title])
			: in_words
			? __("Design a clean {0} with a clear total", [title])
			: table
			? __("Design a clean {0} around the {1} table", [title, __(table.label)])
			: __("Design a one page summary of this {0}", [title]),
	];
	if (blocks.length > MANY_BLOCKS) ideas.push(__("Keep only the fields a reader needs"));
	if (on_page && lacks_photos(on_page)) {
		ideas.push(__("Add photos to the {0} table", [__(table.label)]));
	}
	if (in_words && !printed.has(in_words.fieldname) && has_value(in_words)) {
		ideas.push(__("Show the total in words"));
	}
	if (meta.is_submittable && !/signat/i.test(text)) ideas.push(__("Add a signature line"));
	if (!photo && !blocks.some((df) => df.fieldtype === "Barcode")) {
		ideas.push(__("Add a QR code of the document number"));
	}
	if (print_format.page_number === "Hide" && !text.includes("{page}")) {
		ideas.push(__("Add page numbers"));
	}
	return ideas.slice(0, MAX_IDEAS);
}

const has_quantities = (table) =>
	Boolean(table) &&
	frappe
		.get_meta(table.options)
		.fields.some((df) => df.fieldtype === "Float" && df.in_list_view);

export function block_ideas(node, layout) {
	if (is_zone(layout, node)) return section_ideas(node, layout);
	if (node.fieldtype === "Table") return table_ideas(node);
	const ideas = [__("Make it bigger"), __("Make it smaller")];
	if (node.align !== "right") ideas.push(__("Align it to the right"));
	const has_label = !node.custom && !is_image(node) && node.show_label !== "hide";
	if (has_label) ideas.push(__("Hide its label"));
	return ideas;
}

function table_ideas(table) {
	const columns = table.table_columns || [];
	const names = columns.map((column) => column.fieldname);
	const long_text = columns.find((column, i) => i && column.fieldtype === "Text Editor");
	const ideas = [];
	if (lacks_photos(table)) ideas.push(__("Add a photo to each row"));
	if (long_text && names.length > 2) {
		ideas.push(
			__("Put {0} under {1} in one column", [__(long_text.label), __(columns[0].label)])
		);
	}
	if (columns.length > 5) ideas.push(__("Use fewer columns"));
	if (table.table_bordered !== false)
		ideas.push(__("Remove the boxes, keep lines between rows"));
	ideas.push(__("Make the rows more compact"));
	return ideas.slice(0, MAX_IDEAS);
}

function section_ideas(section, layout) {
	const is_body = layout.sections.includes(section);
	const ideas = [];
	if (section.columns?.length === 1 && [...fields(section)].length > 3) {
		ideas.push(__("Split it into two columns"));
	}
	if (is_body && !section.keep_together) ideas.push(__("Keep it together on one page"));
	ideas.push(__("Add more space around it"));
	if (is_body) ideas.push(__("Give it a light background"));
	return ideas;
}
