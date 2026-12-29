import { computed, ref, watch } from "vue";
import { layout_nodes } from "../layout";

const rows_field = (df) => (df.fieldtype === "Repeater" ? df.source : df.fieldname);

export function useConditions(layout, preview_doc) {
	const results = ref({});
	const conditions = computed(() => {
		const out = new Set();
		for (const node of layout_nodes(layout.value)) {
			for (const expr of [
				node.visible_if,
				...(node.table_columns || []).map((col) => col.column_condition),
			]) {
				if (expr?.trim()) out.add(expr.trim());
			}
		}
		return [...out];
	});
	const row_conditions = computed(() =>
		[...layout_nodes(layout.value)]
			.filter((node) => node.row_condition?.trim() && rows_field(node))
			.map((node) => [rows_field(node), node.row_condition.trim()])
	);
	let seq = 0;
	const check = frappe.utils.debounce(() => {
		const doc = preview_doc.value;
		const mine = ++seq;
		if (!doc?.name || !(conditions.value.length || row_conditions.value.length))
			return (results.value = {});
		frappe
			.call("frappe.utils.print_format_generator.check_conditions", {
				doctype: doc.doctype,
				name: doc.name,
				conditions: conditions.value,
				row_conditions: row_conditions.value,
			})
			.then((r) => mine === seq && (results.value = r.message || {}));
	}, 400);
	watch(
		[
			() => JSON.stringify([conditions.value, row_conditions.value]),
			() => preview_doc.value?.name,
		],
		check,
		{ immediate: true }
	);

	const condition_state = (expr) => results.value[(expr || "").trim()] || {};
	const is_visible = (expr) => !(expr || "").trim() || condition_state(expr).visible !== false;
	const printed_rows = (df) => {
		const table = rows_field(df);
		const rows = (preview_doc.value?.[table] || []).map((row, i) => ({ row, i }));
		const printed = condition_state(df.row_condition).rows?.[table];
		if (!printed) return rows;
		const names = new Set(printed);
		return rows.filter(({ row }) => names.has(row.name));
	};
	const column_prints = (df, col) => {
		if (!is_visible(col.column_condition)) return false;
		const rows = printed_rows(df);
		if (!rows.length || col.fieldname === "idx" || col.fieldtype === "Blank") return true;
		const field = frappe.meta.get_docfield(df.options, col.fieldname) || col;
		if (["Float", "Currency"].includes(field.fieldtype) && !field.print_hide_if_no_value)
			return true;
		return rows.some(({ row }) => {
			const value = row[col.fieldname];
			return typeof value === "string" ? !!strip_html(value).trim() : !!value;
		});
	};
	return { condition_state, is_visible, printed_rows, column_prints };
}
