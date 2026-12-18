import { h, computed } from "vue";
import DropdownRow from "./DropdownRow.js";
import TextRow from "./TextRow.js";
import SizeRow from "./SizeRow.js";
import ToggleRow from "./ToggleRow.js";
import { useSelectedField } from "./useSelectedField.js";

export default {
	name: "BarcodeRows",
	setup() {
		const { store, selected_field, set_field_prop } = useSelectedField();

		const formats = [
			"CODE128",
			"CODE39",
			"EAN13",
			"EAN8",
			"EAN14",
			"UPCA",
			"ISBN13",
			"ITF",
			"GS1_128",
			"QR",
		].map((f) => ({ value: f, label: f }));
		const field_options = computed(() => [
			{ label: __("Static value"), value: "" },
			{ label: __("ID (name)"), value: "name" },
			...(store.meta.value?.fields || [])
				.filter((f) => !frappe.model.no_value_type.includes(f.fieldtype))
				.map((f) => ({ label: f.label || f.fieldname, value: f.fieldname })),
		]);
		return () => {
			const field = selected_field.value;
			return [
				field.custom
					? h(DropdownRow, {
							label: __("Value from"),
							modelValue: field.barcode_field || "",
							options: field_options.value,
							"onUpdate:modelValue": (v) => set_field_prop("barcode_field", v),
					  })
					: null,
				field.custom && !field.barcode_field
					? h(TextRow, {
							label: __("Value"),
							placeholder: __("Text or {fieldname}"),
							modelValue: field.barcode_value,
							"onUpdate:modelValue": (v) => (field.barcode_value = v),
					  })
					: null,
				field.custom
					? h(DropdownRow, {
							label: __("Format"),
							modelValue: field.barcode_format || "CODE128",
							options: formats,
							"onUpdate:modelValue": (v) => (field.barcode_format = v),
					  })
					: null,
				h(SizeRow, {
					label: __("Size"),
					min: 40,
					max: 500,
					fallback: field.barcode_format === "QR" ? 130 : 200,
					modelValue: field.width,
					"onUpdate:modelValue": (v) => (field.width = v),
				}),
				field.custom && field.barcode_format !== "QR"
					? h(ToggleRow, {
							label: __("Value text"),
							modelValue: field.show_text !== false,
							"onUpdate:modelValue": (v) => set_field_prop("show_text", v, true),
					  })
					: null,
			];
		};
	},
};
