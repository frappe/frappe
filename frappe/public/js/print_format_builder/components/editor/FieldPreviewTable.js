import { h, computed, inject } from "vue";
import { useColumnResize } from "../../composables/useColumnResize.js";
import { useFieldFormat } from "../../composables/useFieldFormat.js";

export default {
	props: ["df"],
	setup(props) {
		const store = inject("$store");
		const preview_doc = computed(() => store.preview_doc.value);

		const {
			cell_style,
			frame_style,
			is_image_field,
			cell_server_html,
			format_cell,
			has_merge,
			image_merge,
			row_merges,
			merged_line,
			cell_image,
			thumb_box,
			thumb,
		} = useFieldFormat(props, store, preview_doc);

		const { start: start_column_resize } = useColumnResize();

		function start_col_resize(e, ci) {
			const cols = props.df.table_columns;
			const left = cols[ci];
			const right = cols[ci + 1];
			if (!right) return;
			const table_width = e.target.closest("table").getBoundingClientRect().width;
			const start_x = e.clientX;
			const start_left = left.width || 10;
			const start_right = right.width || 10;
			const on_move = (ev) => {
				let delta = Math.round(((ev.clientX - start_x) / table_width) * 100);
				delta = Math.max(5 - start_left, Math.min(start_right - 5, delta));
				left.width = start_left + delta;
				right.width = start_right - delta;
			};
			start_column_resize(e.target, "col-resize-handle--active", on_move);
		}
		function cell_attrs(col, base) {
			return {
				key: col.fieldname,
				class: [base, { "column-value--merged": has_merge(col) }],
				"data-fieldtype": col.fieldtype,
				"data-fieldname": col.fieldname,
				style: (col.width ? "width: " + col.width + "%; " : "") + cell_style(props.df),
			};
		}
		function header(col, ci) {
			return h("th", cell_attrs(col, "column-header"), [
				col.label || (col.fieldtype === "Blank" ? "" : col.fieldname),
				ci < props.df.table_columns.length - 1 &&
					h("span", {
						class: "col-resize-handle",
						onPointerdown(e) {
							e.preventDefault();
							e.stopPropagation();
							start_col_resize(e, ci);
						},
						onMousedown(e) {
							e.preventDefault();
							e.stopPropagation();
						},
						onClick: (e) => e.stopPropagation(),
					}),
			]);
		}
		function thumbnail(col, row) {
			const src = cell_image(col, row);
			if (src)
				return h("img", {
					src,
					class: "cell-thumb-img",
					style: thumb_box(col),
					alt: col.label || col.fieldname,
				});
			const { style, abbr } = thumb(col, row);
			return h("span", { class: "cell-thumb", style }, abbr);
		}
		function cell(col, row, i) {
			if (has_merge(col))
				return h("div", { class: "cell-merged" }, [
					image_merge(col) && thumbnail(col, row),
					h(
						"div",
						{
							class: [
								"cell-lines",
								{ "cell-lines--horizontal": col.merge_direction === "horizontal" },
							],
						},
						row_merges(col, row, i).map((mf, key) =>
							h("div", {
								key,
								class: ["cell-line", "cell-line--" + (mf.style || "primary")],
								innerHTML: merged_line(row, i, mf),
							})
						)
					),
				]);
			const src = row[col.fieldname];
			if (is_image_field(col, src) && src)
				return h("img", {
					src,
					class: "preview-table-img",
					alt: col.label || col.fieldname,
				});
			const html = cell_server_html(i, col);
			return html
				? h("div", { class: "preview-table-html", innerHTML: html })
				: h("span", String(format_cell(row, col) ?? ""));
		}
		return () => {
			const { df } = props;
			const rows = preview_doc.value[df.fieldname] || [];
			const columns = df.table_columns || [];
			const note = !rows.length
				? __("No rows")
				: rows.length > 4 &&
				  __("+ {0} more rows in this document — all print in the real output", [
						rows.length - 4,
				  ]);
			return [
				df.label && df.show_label !== "hide" && h("div", { class: "label" }, df.label),
				h("table", { class: "table", style: frame_style(df) }, [
					df.table_header !== "none" && h("thead", [h("tr", columns.map(header))]),
					h(
						"tbody",
						rows.slice(0, 4).map((row, i) =>
							h(
								"tr",
								{ key: i, class: i % 2 === 0 ? "odd" : "even" },
								columns.map((col) =>
									h("td", cell_attrs(col, "column-value"), [cell(col, row, i)])
								)
							)
						)
					),
					h("tfoot", [
						h(
							"tr",
							Array.from({ length: columns.length || 1 }, (_, key) =>
								h("td", { key, class: "table-foot" })
							)
						),
					]),
				]),
				note && h("div", { class: "text-muted pfb-table-note" }, note),
			];
		};
	},
};
