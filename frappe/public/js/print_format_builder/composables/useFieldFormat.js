import { computed } from "vue";
import { format_date_value, sanitize_html, thumb_hue } from "../utils";
import { HTML_CONTENT_FIELDTYPES, is_image, is_merge_html, is_merge_image } from "../fieldtypes";

const IMAGE_EXTENSIONS = /\.(png|jpe?g|gif|webp|svg|bmp|ico)(\?.*)?$/i;
const blank = (v) => v === null || v === undefined || v === "";
const isolate_direction = (text) => (text && frappe.utils.is_rtl() ? `\u2068${text}\u2069` : text);

export function useFieldFormat(props, store, preview_doc) {
	const preview_value = computed(() => {
		if (!preview_doc.value || !props.df.fieldname) return null;
		const raw = preview_doc.value[props.df.fieldname];
		if (blank(raw)) return null;
		const ft = props.df.fieldtype;
		if (ft === "Check") return raw ? __("Yes") : __("No");
		const dated = format_date_value(raw, props.df);
		if (dated !== null) return dated;
		try {
			const formatted = frappe.format(
				raw,
				props.df,
				{ only_value: true },
				preview_doc.value
			);
			if (typeof formatted === "string" && formatted.includes("<")) {
				return frappe.utils.html2text(formatted) || String(raw);
			}
			return formatted;
		} catch {
			return String(raw);
		}
	});

	const preview_value_html = computed(() => {
		if (
			!preview_doc.value ||
			!props.df.fieldname ||
			props.df.fieldtype === "Check" ||
			props.df.date_format
		)
			return null;
		const server = store.preview_values.value?.[props.df.fieldname];
		if (blank(server)) return null;
		return sanitize_html(String(server));
	});

	// Same math as macros/Rating.html: value is a 0-1 fraction, df.options holds the star count
	const rating_stars = computed(() => {
		const total = parseInt(props.df.options) || 5;
		const value = (preview_doc.value && preview_doc.value[props.df.fieldname]) || 0;
		return { total, filled: Math.min(Math.floor(value * total + 0.5), total) };
	});

	function is_image_field(col, value) {
		if (is_image(col)) return true;
		if (value && typeof value === "string" && IMAGE_EXTENSIONS.test(value)) return true;
		return false;
	}

	// Border colour needs !important to beat the shared stylesheet's own !important
	// border rules, exactly like the server markup (macros/Table.html) does.
	function cell_style(df) {
		const parts = [];
		if (df.table_cell_padding != null) parts.push(`padding: ${df.table_cell_padding}px`);
		if (df.table_border_color) parts.push(`border-color: ${df.table_border_color} !important`);
		return parts.join("; ");
	}

	function long_word_style(col, row) {
		const words = strip_html(row[col.fieldname]).split(/\s+/);
		return words.some((word) => word.length > 20) ? "overflow-wrap: anywhere" : "";
	}

	function frame_style(df) {
		return {
			...(df.table_radius != null ? { "--pfb-radius": df.table_radius + "px" } : {}),
			...(df.table_header_bg && df.table_header !== "plain"
				? { "--pfb-header-bg": df.table_header_bg }
				: {}),
			...(df.table_min_height
				? { height: df.table_min_height + "px", "--pfb-foot-height": "100%" }
				: {}),
		};
	}

	function repeater_cell(col, i, row) {
		return (col.template || [])
			.map((tok) => {
				if (tok.t === "s") return tok.v || "";
				const server = store.preview_child_values.value?.[props.df.source]?.[i]?.[tok.v];
				if (!blank(server)) {
					return isolate_direction(frappe.utils.html2text(String(server)));
				}
				const child_df = repeater_child_df(tok.v);
				return isolate_direction(
					child_df ? format_cell(row || {}, child_df) : row?.[tok.v] ?? ""
				);
			})
			.join("");
	}

	function repeater_child_df(fieldname) {
		const source = store.meta.value?.fields?.find((f) => f.fieldname === props.df.source);
		if (!source) return null;
		return (
			frappe.get_meta(source.options)?.fields?.find((f) => f.fieldname === fieldname) || null
		);
	}

	function multiselect_display(df) {
		const server = store.preview_values.value?.[df.fieldname];
		if (!blank(server)) {
			return frappe.utils.html2text(String(server));
		}
		const rows = preview_doc.value?.[df.fieldname] || [];
		if (!rows.length) return df.show_empty ? "" : "—";
		const child_meta = frappe.get_meta(df.options);
		const link_field = child_meta?.fields.find((f) => f.fieldtype === "Link");
		if (!link_field) return "—";
		return (
			rows
				.map((r) => r[link_field.fieldname])
				.filter(Boolean)
				.join(", ") || "—"
		);
	}

	function cell_server_html(i, col) {
		if (col.date_format) return null;
		const v = store.preview_child_values.value?.[props.df.fieldname]?.[i]?.[col.fieldname];
		if (blank(v)) return null;
		return sanitize_html(String(v));
	}

	function format_cell(row, col) {
		const raw = row[col.fieldname];
		if (blank(raw)) return "";
		if (col.fieldtype === "Check") return raw ? __("Yes") : __("No");
		const dated = format_date_value(raw, col);
		if (dated !== null) return dated;
		if (HTML_CONTENT_FIELDTYPES.has(col.fieldtype)) return sanitize_html(raw);
		try {
			const formatted = frappe.format(raw, col, { only_value: true }, row);
			if (typeof formatted === "string" && formatted.includes("<")) {
				return frappe.utils.html2text(formatted) || String(raw);
			}
			return formatted;
		} catch {
			return String(raw);
		}
	}

	// The column's own field is always the implicit first (primary) line;
	// col.merged_fields holds only the extra fields merged in beside it.
	function merged_fields(col) {
		const extra = (col.merged_fields || []).filter((mf) => mf && mf.fieldname);
		if (!extra.length) return [];
		return [
			{
				fieldname: col.fieldname,
				fieldtype: col.fieldtype,
				style: "primary",
				date_format: col.date_format,
			},
			...extra,
		];
	}

	function has_merge(col) {
		return (col.merged_fields || []).length > 0;
	}

	function image_merge(col) {
		return merged_fields(col).find((mf) => is_merge_image(mf)) || null;
	}

	function text_merges(col) {
		const img = image_merge(col);
		return merged_fields(col).filter((mf) => mf.fieldname !== img?.fieldname);
	}

	function format_merged(row, i, mf) {
		const fieldname = mf.fieldname;
		const server = store.preview_child_values.value?.[props.df.fieldname]?.[i]?.[fieldname];
		if (!blank(server) && !mf.date_format) {
			return frappe.utils.html2text(String(server)).trim();
		}
		const dcol = frappe.meta.get_docfield(props.df.options, fieldname) || {
			fieldname,
			fieldtype: "Data",
		};
		const val = format_cell(row, { ...dcol, date_format: mf.date_format });
		if (typeof val === "string" && val.includes("<")) {
			return frappe.utils.html2text(val).trim();
		}
		return val;
	}

	function row_merges(col, row, i) {
		return text_merges(col).filter((mf) => !mf.show_label || !blank(merged_text(row, i, mf)));
	}

	function merged_text(row, i, mf) {
		const server = store.preview_child_values.value?.[props.df.fieldname]?.[i];
		if (server && mf.fieldname in server) {
			return frappe.utils.html2text(String(server[mf.fieldname] ?? "")).trim();
		}
		return String(format_merged(row, i, mf) ?? "").trim();
	}

	function merged_label(mf) {
		if (!mf.show_label) return "";
		const label = __(
			frappe.meta.get_label(props.df.options, mf.fieldname),
			null,
			props.df.options
		);
		return `<span class="cell-line-label">${frappe.utils.escape_html(label)}:</span> `;
	}

	function merged_line(row, i, mf) {
		if (!is_merge_html(mf)) {
			return (
				merged_label(mf) +
				isolate_direction(
					frappe.utils.escape_html(String(format_merged(row, i, mf) ?? ""))
				)
			);
		}
		const server = store.preview_child_values.value?.[props.df.fieldname]?.[i]?.[mf.fieldname];
		const raw = blank(server) ? row[mf.fieldname] : server;
		if (blank(raw)) return "";
		return merged_label(mf) + sanitize_html(String(raw));
	}

	function cell_image(col, row) {
		const img = image_merge(col);
		const v = img ? row[img.fieldname] : null;
		return typeof v === "string" && v ? v : null;
	}

	function thumb_box(col) {
		return { "--thumb-size": (col.image_size || 40) + "px" };
	}

	// Initials fallback when an image field is merged but the row has no image.
	function thumb(col, row) {
		const raw = String(row[text_merges(col)[0]?.fieldname] ?? "");
		const hue = thumb_hue(raw);
		return {
			abbr: frappe.get_abbr(raw) || "?",
			style: {
				...thumb_box(col),
				fontSize: Math.floor((col.image_size || 40) * 0.4) + "px",
				background: `hsl(${hue}, 65%, 92%)`,
				color: `hsl(${hue}, 55%, 35%)`,
			},
		};
	}

	const printed_rows = computed(() => store.printed_rows(props.df));

	function rows_note(shown) {
		const printed = printed_rows.value.length;
		const total = preview_doc.value?.[props.df.source || props.df.fieldname]?.length;
		if (printed < total) return __("{0} of {1} rows print", [printed, total]);
		return printed > shown ? __("+ {0} more rows print", [printed - shown]) : "";
	}

	return {
		printed_rows,
		rows_note,
		preview_value,
		preview_value_html,
		rating_stars,
		is_image_field,
		cell_style,
		long_word_style,
		frame_style,
		repeater_cell,
		multiselect_display,
		cell_server_html,
		format_cell,
		has_merge,
		image_merge,
		format_merged,
		merged_line,
		row_merges,
		cell_image,
		thumb_box,
		thumb,
	};
}
