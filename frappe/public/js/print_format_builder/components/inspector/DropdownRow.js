import { h } from "vue";
import InspectorRow from "./InspectorRow.js";

export default {
	name: "DropdownRow",
	props: {
		label: { type: String, required: true },
		modelValue: { type: [String, Number], default: "" },
		options: { type: Array, required: true },
		placeholder: { type: String, default: "" },
		stacked: { type: Boolean, default: false },
	},
	emits: ["update:modelValue"],
	setup(props, { emit }) {
		return () =>
			h(InspectorRow, { label: props.label, stacked: props.stacked }, () =>
				h(
					"select",
					{
						class: "form-control form-control-sm pfb-insp-select",
						value: props.modelValue ?? "",
						onChange: (e) => emit("update:modelValue", e.target.value),
					},
					[
						props.placeholder
							? h(
									"option",
									{ value: "", disabled: true, hidden: true },
									props.placeholder
							  )
							: null,
						...props.options.map((o) =>
							h("option", { key: o.value, value: o.value }, o.label)
						),
					]
				)
			);
	},
};
