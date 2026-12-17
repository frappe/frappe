import { h, computed } from "vue";
import SelectRow from "./SelectRow.js";
import SizeRow from "./SizeRow.js";
import { useDoctypeFields } from "../../composables/useDoctypeFields.js";
import { value_field_opts } from "../../utils.js";
import { useSelectedField } from "./useSelectedField.js";

export default {
	name: "LinkedFieldRows",
	setup() {
		const { store, selected_field } = useSelectedField();

		const link_fieldname = computed(
			() => (selected_field.value?.link_path || "").split(".")[0] || ""
		);
		const link_target_fieldname = computed(
			() => (selected_field.value?.link_path || "").split(".")[1] || ""
		);
		const link_field_options = computed(() =>
			(store.meta.value?.fields || [])
				.filter((f) => f.fieldtype === "Link" && f.options)
				.map((f) => ({
					label: `${f.label || f.fieldname} (${f.options})`,
					value: f.fieldname,
				}))
		);
		const link_target_fields = useDoctypeFields(
			computed(
				() =>
					(store.meta.value?.fields || []).find(
						(f) => f.fieldname === link_fieldname.value && f.fieldtype === "Link"
					)?.options
			)
		);
		const link_target_options = computed(() => value_field_opts(link_target_fields.value));
		const linked_is_image = computed(
			() =>
				link_target_fields.value.find((f) => f.fieldname === link_target_fieldname.value)
					?.fieldtype === "Attach Image"
		);

		function set_link_fieldname(fieldname) {
			selected_field.value.link_path = fieldname ? fieldname + "." : "";
		}
		function set_link_target(fieldname) {
			selected_field.value.link_path = `${link_fieldname.value}.${fieldname}`;
			const target = link_target_fields.value.find((f) => f.fieldname === fieldname);
			if (target) selected_field.value.label = target.label || fieldname;
		}
		return () => [
			h(SelectRow, {
				label: __("Link"),
				modelValue: link_fieldname.value,
				options: link_field_options.value,
				placeholder: __("Select a link field"),
				"onUpdate:modelValue": set_link_fieldname,
			}),
			link_fieldname.value
				? h(SelectRow, {
						label: __("Field"),
						modelValue: link_target_fieldname.value,
						options: link_target_options.value,
						placeholder: __("Select a field"),
						"onUpdate:modelValue": set_link_target,
				  })
				: null,
			linked_is_image.value
				? h(SizeRow, {
						label: __("Size"),
						modelValue: selected_field.value.width,
						"onUpdate:modelValue": (v) => (selected_field.value.width = v),
				  })
				: null,
		];
	},
};
