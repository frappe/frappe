import { model, title_props } from "./bindings.js";
import { action, column_row } from "./column_controls.js";
import { h, withDirectives, vModelText, computed, ref, watch } from "vue";
import draggable from "vuedraggable";
import Autocomplete from "../../../vue-components/Autocomplete.js";
import LabelField from "./LabelField.js";
import DropdownRow from "./DropdownRow.js";
import TextRow from "./TextRow.js";
import SegmentedRow from "./SegmentedRow.js";
import InspectorSection from "./InspectorSection.js";
import StepperRow from "./StepperRow.js";
import Stepper from "./Stepper.js";
import StyleSection from "./StyleSection.js";
import ColorField from "./ColorField.js";
import VisibilitySection from "./VisibilitySection.js";
import { useSelectedField } from "./useSelectedField.js";
import { is_merge_html, is_merge_image } from "../../fieldtypes.js";
import { clamp_column_width, date_format_opts, is_date_field, set_prop } from "../../utils.js";

export default {
	name: "TableFieldInspector",
	setup() {
		const { selected_field, preview_doc, set_field_prop } = useSelectedField();

		let table_style = computed(() => selected_field.value?.table_style ?? "lined");
		let table_bordered = computed(() => selected_field.value?.table_bordered ?? true);
		let table_header = computed(() => selected_field.value?.table_header ?? "styled");
		let table_cell_padding = computed(() => selected_field.value?.table_cell_padding ?? null);
		let table_radius = computed(() => selected_field.value?.table_radius ?? null);
		let table_min_height = computed(() => selected_field.value?.table_min_height ?? null);
		let table_header_bg = computed(() => selected_field.value?.table_header_bg ?? "");
		let table_border_color = computed(() => selected_field.value?.table_border_color ?? "");
		let has_lines = computed(
			() =>
				table_bordered.value !== false ||
				table_style.value === "lined" ||
				table_header.value === "plain"
		);

		const set_cell_padding = (v) => set_field_prop("table_cell_padding", v);
		const set_table_radius = (v) => set_field_prop("table_radius", v);

		const LOOKS = {
			grid: { style: "lined", bordered: true },
			rows: { style: "lined", bordered: false },
			striped: { style: "striped", bordered: false },
			clean: { style: "plain", bordered: false },
		};

		const table_look_opts = [
			{ value: "grid", label: __("Grid") },
			{ value: "rows", label: __("Rows") },
			{ value: "striped", label: __("Striped") },
			{ value: "clean", label: __("None") },
		];

		let table_look = computed(
			() =>
				Object.keys(LOOKS).find(
					(k) =>
						LOOKS[k].style === table_style.value &&
						LOOKS[k].bordered === table_bordered.value
				) ?? null
		);

		function set_table_look(look) {
			const { style, bordered } = LOOKS[look];
			set_field_prop("table_style", style, "lined");
			set_field_prop("table_bordered", bordered, true);
		}

		let child_value_fields = computed(() => {
			const dt = selected_field.value?.options;
			const meta = dt && frappe.get_meta(dt);
			if (!meta) return [];
			return meta.fields.filter((f) => !frappe.model.no_value_type.includes(f.fieldtype));
		});

		function to_field_opts(fields) {
			return fields.map((f) => ({
				label: f.label || f.fieldname,
				value: f.fieldname,
				badge: f.fieldtype,
			}));
		}

		let available_columns = computed(() => {
			if (!selected_field.value?.options) return [];
			const existing = new Set(
				(selected_field.value.table_columns || []).map((c) => c.fieldname)
			);
			const standard = [{ label: __("Sr No."), fieldname: "idx", fieldtype: "Data" }];
			return standard
				.concat(child_value_fields.value.filter((f) => f.fieldname !== "name"))
				.filter((f) => !existing.has(f.fieldname))
				.concat({ label: __("Blank column"), fieldname: "__blank", fieldtype: "Blank" });
		});

		let available_column_opts = computed(() => to_field_opts(available_columns.value));

		function pick_column(opt) {
			const meta = frappe.get_meta(selected_field.value.options);
			let entry;
			if (opt.value === "idx") {
				entry = { label: __("Sr No."), fieldname: "idx", fieldtype: "Data", width: 10 };
			} else if (opt.value === "__blank") {
				entry = {
					label: "",
					fieldname: `blank_${frappe.utils.get_random(6)}`,
					fieldtype: "Blank",
					width: 10,
				};
			} else {
				const df = meta?.fields.find((f) => f.fieldname === opt.value);
				if (!df) return;
				entry = {
					label: df.label,
					fieldname: df.fieldname,
					fieldtype: df.fieldtype,
					options: df.options,
					width: 10,
				};
			}
			if (!selected_field.value.table_columns) selected_field.value.table_columns = [];
			selected_field.value.table_columns = [...selected_field.value.table_columns, entry];
		}

		function column_sample(col) {
			const rows = preview_doc.value?.[selected_field.value.fieldname] || [];
			return rows.find((r) => r[col.fieldname])?.[col.fieldname];
		}

		function remove_table_column(idx) {
			selected_field.value.table_columns.splice(idx, 1);
			selected_field.value.table_columns = [...selected_field.value.table_columns];
			expanded_col.value = null;
		}

		watch(selected_field, () => (expanded_col.value = null));

		function set_width(col, value) {
			col.width = clamp_column_width(value);
		}

		let expanded_col = ref(null);

		const merge_style_opts = [
			{ value: "primary", label: __("Primary") },
			{ value: "secondary", label: __("Secondary") },
			{ value: "mono-sm", label: __("Code") },
			{ value: "muted-sm", label: __("Muted") },
		];

		const merge_direction_opts = [
			{ value: "vertical", label: __("Vertical") },
			{ value: "horizontal", label: __("Horizontal") },
		];

		function find_field(fieldname) {
			return child_value_fields.value.find((f) => f.fieldname === fieldname);
		}

		function merge_field_label(mf) {
			return find_field(mf.fieldname)?.label || mf.fieldname;
		}

		function merge_field_opts(col) {
			const used = new Set([
				col.fieldname,
				...(col.merged_fields || []).map((m) => m.fieldname),
			]);
			return to_field_opts(child_value_fields.value.filter((f) => !used.has(f.fieldname)));
		}

		function is_image_merge(mf) {
			return is_merge_image(mf);
		}

		function ensure_merged(col) {
			if (!Array.isArray(col.merged_fields)) col.merged_fields = [];
			return col.merged_fields;
		}

		function add_merged_field(col, fieldname) {
			const f = find_field(fieldname);
			const mf = ensure_merged(col);
			if (!f) return;
			const entry = {
				fieldname: f.fieldname,
				fieldtype: f.fieldtype,
				style: mf.length ? "muted-sm" : "secondary",
			};
			if (!is_merge_image(entry) && !is_merge_html(entry)) entry.show_label = 1;
			mf.push(entry);
		}

		function remove_merged_field(col, mi) {
			col.merged_fields.splice(mi, 1);
		}

		function adjust_image_size(col, delta) {
			col.image_size = Math.max(16, Math.min(200, (col.image_size || 40) + delta));
		}

		function set_image_size(col, value) {
			const v = parseInt(value);
			col.image_size = isNaN(v) ? 40 : Math.max(16, Math.min(200, v));
		}
		function table_settings() {
			const field = selected_field.value;
			return [
				h(LabelField, title_props(field, __("Table title"))),
				h(DropdownRow, {
					label: __("Style"),
					modelValue: table_look.value ?? "",
					options: table_look_opts,
					placeholder: table_look.value === null ? __("Custom") : "",
					"onUpdate:modelValue": set_table_look,
				}),
				h(SegmentedRow, {
					label: __("Header"),
					modelValue: table_header.value,
					options: [
						{ value: "styled", label: __("Styled") },
						{ value: "plain", label: __("Plain") },
						{ value: "none", label: __("None") },
					],
					"onUpdate:modelValue": (v) => (field.table_header = v),
				}),
				h(StepperRow, {
					label: __("Cell padding"),
					modelValue: table_cell_padding.value,
					base: 7,
					placeholder: __("auto"),
					allowEmpty: true,
					"onUpdate:modelValue": set_cell_padding,
				}),
				h(StepperRow, {
					label: __("Radius"),
					modelValue: table_radius.value,
					placeholder: __("none"),
					allowEmpty: true,
					"onUpdate:modelValue": set_table_radius,
				}),
				h(StepperRow, {
					label: __("Min height"),
					modelValue: table_min_height.value,
					base: 100,
					step: 10,
					placeholder: __("auto"),
					allowEmpty: true,
					"onUpdate:modelValue": (v) => set_field_prop("table_min_height", v),
				}),
			];
		}
		function image_size(col) {
			return h("div", { title: __("Image size") }, [
				h(Stepper, {
					sm: true,
					min: 16,
					value: col.image_size || 40,
					onDecrement: () => adjust_image_size(col, -4),
					onIncrement: () => adjust_image_size(col, 4),
					onInput: (v) => set_image_size(col, v),
				}),
			]);
		}
		function text_style(field) {
			return h(
				"select",
				{
					class: "form-control form-control-sm pfb-insp-select",
					style: { width: "104px", flex: "none" },
					value: field.style,
					title: __("Text style"),
					onChange: (e) => (field.style = e.target.value),
				},
				merge_style_opts.map((s) => h("option", { key: s.value, value: s.value }, s.label))
			);
		}
		function merged_row(col, { element: field, index }) {
			const image = is_image_merge(field);
			return h("div", { class: "pfb-col-row" }, [
				h("span", { class: "pfb-merge-drag", innerHTML: frappe.utils.icon("grip", "xs") }),
				h(
					"span",
					{
						class: "pfb-insp-label",
						style: { flex: 1, minWidth: 0, color: "var(--text-color)" },
					},
					merge_field_label(field)
				),
				image ? image_size(col) : text_style(field),
				!image && !is_merge_html(field)
					? action(
							"tag",
							__("Show label"),
							() => set_prop(field, "show_label", field.show_label ? 0 : 1, 0),
							{
								"data-variant": field.show_label ? "subtle" : "ghost",
								"aria-pressed": field.show_label ? "true" : "false",
							}
					  )
					: null,
				action("x", __("Remove field"), () => remove_merged_field(col, index), {
					"data-theme": "red",
				}),
			]);
		}
		function column_editor(col) {
			const merged = col.merged_fields?.length;
			const options = col.fieldtype === "Blank" ? [] : merge_field_opts(col);
			return h("div", { class: "pfb-col-editor" }, [
				h("div", { class: "pfb-insp-section-body" }, [
					h(StepperRow, {
						label: __("Width"),
						modelValue: col.width,
						min: 5,
						step: 5,
						unit: "%",
						"onUpdate:modelValue": (v) => set_width(col, v),
					}),
					is_date_field(col)
						? h(DropdownRow, {
								label: __("Date format"),
								options: date_format_opts(column_sample(col)),
								modelValue: col.date_format || "",
								"onUpdate:modelValue": (v) => set_prop(col, "date_format", v, ""),
						  })
						: null,
				]),
				merged
					? h(
							draggable,
							{
								list: col.merged_fields,
								handle: ".pfb-merge-drag",
								animation: 150,
								itemKey: "fieldname",
								class: "pfb-col-list",
							},
							{ item: (item) => merged_row(col, item) }
					  )
					: null,
				options.length
					? h("div", { class: "pfb-col-add-row" }, [
							h(Autocomplete, {
								options,
								placeholder: __("Add field..."),
								onSelect: (opt) => add_merged_field(col, opt.value),
							}),
					  ])
					: null,
				merged
					? h("div", { class: "pfb-merge-direction" }, [
							h(SegmentedRow, {
								label: __("Direction"),
								modelValue: col.merge_direction || "vertical",
								options: merge_direction_opts,
								"onUpdate:modelValue": (v) => (col.merge_direction = v),
							}),
					  ])
					: null,
				h(TextRow, {
					class: "pfb-col-cond",
					stacked: true,
					label: __("Show column when"),
					placeholder: __("e.g. doc.apply_discount"),
					...model(col, "column_condition", ""),
				}),
			]);
		}
		function column({ element: col, index }) {
			const label = withDirectives(
				h("input", {
					class: "pfb-col-label-input",
					type: "text",
					"onUpdate:modelValue": (v) => (col.label = v),
					placeholder: col.fieldtype === "Blank" ? __("Blank column") : col.fieldname,
					title: col.fieldname,
				}),
				[[vModelText, col.label]]
			);
			return h("div", { class: "pfb-col-item" }, [
				column_row(
					label,
					index,
					expanded_col,
					remove_table_column,
					__("Merge fields"),
					col.merged_fields?.length
				),
				expanded_col.value === index ? column_editor(col) : null,
			]);
		}
		function columns() {
			return h("div", [
				available_columns.value.length
					? h("div", { class: "pfb-col-add-row top" }, [
							h(Autocomplete, {
								options: available_column_opts.value,
								placeholder: __("Add column..."),
								onSelect: pick_column,
							}),
					  ])
					: h(
							"div",
							{ class: "pfb-insp-hint text-muted pfb-col-add-row top" },
							__("All available columns added.")
					  ),
				h(
					draggable,
					{
						list: selected_field.value.table_columns,
						handle: ".pfb-col-drag",
						animation: 150,
						itemKey: "fieldname",
						class: "pfb-col-list",
					},
					{ item: column }
				),
			]);
		}
		function style_settings() {
			return [
				h("div", { class: "pfb-insp-section-body" }, [
					table_header.value === "styled"
						? h(ColorField, {
								label: __("Header"),
								modelValue: table_header_bg.value,
								placeholder: __("Default"),
								"onUpdate:modelValue": (v) => set_field_prop("table_header_bg", v),
						  })
						: null,
					has_lines.value
						? h(ColorField, {
								label: __("Border"),
								modelValue: table_border_color.value,
								placeholder: __("Default"),
								"onUpdate:modelValue": (v) =>
									set_field_prop("table_border_color", v),
						  })
						: null,
				]),
				h(StyleSection, {
					label: __("Custom CSS"),
					...model(selected_field.value, "custom_style"),
				}),
			];
		}
		function visibility() {
			return [
				h(VisibilitySection, model(selected_field.value, "visible_if")),
				h(
					TextRow,
					{
						class: "pfb-row-cond",
						stacked: true,
						label: __("Show row when"),
						placeholder: __("e.g. row.qty > 0"),
						...model(selected_field.value, "row_condition", ""),
					},
					() =>
						h("p", { class: "pfb-insp-hint text-muted" }, [
							__("Leave blank to show every row. Reference the row with") + " ",
							h("code", "row.fieldname"),
							".",
						])
				),
			];
		}
		return () =>
			h("div", { class: "pfb-insp-body" }, [
				h(InspectorSection, { label: __("Table") }, table_settings),
				h(
					InspectorSection,
					{ label: __("Columns"), padded: false },
					{
						head: () =>
							h(
								"span",
								{ class: "pfb-insp-col-count text-muted" },
								(selected_field.value.table_columns || []).length
							),
						default: columns,
					}
				),
				h(
					InspectorSection,
					{ label: __("Style"), initOpen: false, padded: false },
					style_settings
				),
				h(InspectorSection, { label: __("Visibility"), padded: false }, visibility),
			]);
	},
};
