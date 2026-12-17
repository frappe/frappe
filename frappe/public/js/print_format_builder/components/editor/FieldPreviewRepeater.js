import { h, computed, inject } from "vue";
import { useFieldFormat } from "../../composables/useFieldFormat.js";

export default {
	props: ["df"],
	setup(props) {
		const store = inject("$store");
		const preview_doc = computed(() => store.preview_doc.value);
		const { repeater_cell } = useFieldFormat(props, store, preview_doc);
		return () => {
			const { df } = props;
			const rows = preview_doc.value[df.source] || [];
			const columns = df.repeater_columns || [];
			const note = !rows.length
				? df.source
					? __("No rows")
					: __("Pick a source table")
				: rows.length > 6 &&
				  __("+ {0} more rows in this document — all print in the real output", [
						rows.length - 6,
				  ]);
			return [
				df.label && df.show_label !== "hide" && h("div", { class: "label" }, df.label),
				h("table", { class: "pfb-repeater-table" }, [
					h(
						"colgroup",
						columns.map((col, key) =>
							h("col", { key, style: col.width ? { width: col.width + "%" } : {} })
						)
					),
					h(
						"tbody",
						rows.slice(0, 6).map((row, i) =>
							h(
								"tr",
								{ key: i },
								columns.map((col, key) =>
									h(
										"td",
										{
											class: "pfb-repeater-cell",
											key,
											style: {
												textAlign: col.align || "left",
												color: col.color,
											},
										},
										String(repeater_cell(col, i, row) ?? "")
									)
								)
							)
						)
					),
				]),
				note && h("div", { class: "text-muted pfb-table-note" }, note),
			];
		};
	},
};
