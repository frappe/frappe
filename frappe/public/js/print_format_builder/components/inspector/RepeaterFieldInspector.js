import { column_row } from "./column_controls.js";
import { model, title_props } from "./bindings.js";
import { h, computed, inject, ref } from "vue";
import draggable from "vuedraggable";
import SelectRow from "./SelectRow.js";
import LabelField from "./LabelField.js";
import TemplateInput from "./TemplateInput.js";
import SegmentedRow from "./SegmentedRow.js";
import StepperRow from "./StepperRow.js";
import ColorField from "./ColorField.js";
import InspectorSection from "./InspectorSection.js";
import StyleSection from "./StyleSection.js";
import { align_opts } from "./align_opts.js";
import { useSelectedField } from "./useSelectedField.js";
import { table_field_opts, value_field_opts } from "../../utils.js";

export default {
	name: "RepeaterFieldInspector",
	setup() {
		let { meta } = inject("$store");
		const { selected_field } = useSelectedField();

		let repeater_source_opts = computed(() => table_field_opts(meta.value?.fields));

		let repeater_field_opts = computed(() => {
			const src = (meta.value?.fields || []).find(
				(f) => f.fieldname === selected_field.value?.source
			);
			const child_meta = src?.options ? frappe.get_meta(src.options) : null;
			return value_field_opts(child_meta?.fields).filter((o) => o.value !== "name");
		});

		function add_repeater_column() {
			if (!selected_field.value.repeater_columns) selected_field.value.repeater_columns = [];
			selected_field.value.repeater_columns.push({ template: [], align: "left" });
		}

		function remove_repeater_column(i) {
			selected_field.value.repeater_columns.splice(i, 1);
		}

		const expanded_col = ref(null);

		function set_width(col, value) {
			if (value == null) {
				delete col.width;
				return;
			}
			col.width = Math.max(5, Math.min(100, parseInt(value) || 10));
		}
		function column({ element: col, index }) {
			return h("div", { class: "pfb-col-item" }, [
				column_row(
					h(TemplateInput, {
						...model(col, "template"),
						fields: repeater_field_opts.value,
					}),
					index,
					expanded_col,
					remove_repeater_column,
					__("Column settings")
				),
				expanded_col.value === index
					? h("div", { class: "pfb-col-editor pfb-insp-section-body" }, [
							h(StepperRow, {
								label: __("Width"),
								modelValue: col.width ?? null,
								min: 5,
								step: 5,
								unit: "%",
								placeholder: __("auto"),
								allowEmpty: true,
								"onUpdate:modelValue": (v) => set_width(col, v),
							}),
							h(SegmentedRow, {
								label: __("Align"),
								...model(col, "align"),
								options: align_opts,
							}),
							h(ColorField, { label: __("Colour"), ...model(col, "color") }),
					  ])
					: null,
			]);
		}
		return () => {
			const field = selected_field.value;
			return h("div", { class: "pfb-insp-body" }, [
				h(InspectorSection, { label: __("Custom Table") }, () => [
					h(SelectRow, {
						label: __("Source"),
						...model(field, "source"),
						options: repeater_source_opts.value,
						placeholder: __("Select table…"),
					}),
					field.source
						? h(LabelField, title_props(field, __("Optional heading")))
						: null,
				]),
				field.source
					? h(InspectorSection, { label: __("Columns"), padded: false }, () => [
							h(
								draggable,
								{
									list: field.repeater_columns,
									handle: ".pfb-col-drag",
									animation: 150,
									itemKey: (col) => field.repeater_columns.indexOf(col),
									class: "pfb-col-list",
								},
								{ item: column }
							),
							h("div", { class: "pfb-col-add-row" }, [
								h(
									"button",
									{ class: "pfb-add-btn", onClick: add_repeater_column },
									[
										h("span", { innerHTML: frappe.utils.icon("plus", "xs") }),
										" " + __("Add column"),
									]
								),
							]),
					  ])
					: null,
				h(InspectorSection, { label: __("Style"), initOpen: false, padded: false }, () =>
					h(StyleSection, model(field, "custom_style"))
				),
			]);
		};
	},
};
