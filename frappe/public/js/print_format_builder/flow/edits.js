import { is_printable_docfield } from "../fieldtypes";
import { get_table_columns } from "../utils";
import { fields, zones } from "../layout";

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

export const printable_tables = (meta) =>
	meta.fields.filter(
		(df) => df.fieldtype === "Table" && is_printable_docfield(df) && !df.print_hide
	);
