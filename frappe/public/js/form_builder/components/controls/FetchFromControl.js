import { useStore } from "../../store.js";
import { load_doctype_model } from "../../utils.js";
import { h, ref, computed, watch } from "vue";
import { computedAsync } from "@vueuse/core";
import SelectControl from "./SelectControl.js";
export default {
	props: ["df", "value", "read_only", "modelValue"],
	emits: ["update:modelValue"],
	setup(props, { emit }) {
		let store = useStore();

		let doctype = ref("");
		let fieldname = ref("");
		const doctypes = computed(() =>
			store
				.get_updated_fields()
				.filter((df) => df.fieldtype == "Link")
				.filter((df) => df.options && df.fieldname != store.form.selected_field.fieldname)
				.sort((a, b) => a.options.localeCompare(b.options))
				.map((df) => ({
					label: `${df.options} (${df.fieldname})`,
					value: df.fieldname,
					doctype_name: df.options,
				}))
		);

		const doctype_df = computed(() => {
			let options = [{ label: __("Select DocType"), value: "" }, ...doctypes.value];
			return { fieldtype: "Select", label: __("Fetch From"), options };
		});

		let field_df = computedAsync(async () => {
			let options = [{ label: __("Select Field"), value: "" }];
			let df = { fieldtype: "Select", label: __("Fetch From"), options };
			if (!doctype.value) return df;
			let doctype_name = doctypes.value.find(
				(df) => df.value == doctype.value
			)?.doctype_name;
			if (!doctype_name) return df;

			if (props.value?.split(".")[0] != doctype.value) {
				fieldname.value = "";
			}

			await load_doctype_model(doctype_name);

			let fields = frappe.meta
				.get_docfields(doctype_name, null, {
					fieldtype: ["not in", frappe.model.no_value_type],
				})
				.sort((a, b) => {
					if (a.label && b.label) {
						return a.label.localeCompare(b.label);
					}
				})
				.map((df) => ({
					label: `${df.label || __("No Label")} (${df.fieldtype})`,
					value: df.fieldname,
				}));

			df.options = df.options.concat(fields);
			return df;
		}, {});

		watch(
			() => props.value,
			(value) => {
				if (value) [doctype.value, fieldname.value] = value.split(".") || ["", ""];
			},
			{ immediate: true }
		);

		watch([() => doctype.value, () => fieldname.value], ([doctype_value, fieldname_value]) => {
			let [doctype_name, field_name] = props.value?.split(".") || ["", ""];
			if (doctype_value != doctype_name || fieldname_value != field_name) {
				let fetch_expression = "";
				if (doctype_value && fieldname_value) {
					fetch_expression = `${doctype_value}.${fieldname_value}`;
				}
				emit("update:modelValue", fetch_expression);
			}
		});

		return () =>
			h("div", [
				h(SelectControl, {
					df: doctype_df.value,
					value: doctype.value,
					read_only: props.read_only,
					modelValue: doctype.value,
					"onUpdate:modelValue": (v) => (doctype.value = v),
				}),
				doctype.value &&
					h(SelectControl, {
						df: field_df.value,
						value: fieldname.value,
						read_only: props.read_only,
						modelValue: fieldname.value,
						"onUpdate:modelValue": (v) => (fieldname.value = v),
						no_label: true,
					}),
			]);
	},
};
