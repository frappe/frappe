import { h } from "vue";
import InspectorRow from "./InspectorRow.js";

export default {
	name: "TextRow",
	props: {
		label: { type: String, required: true },
		modelValue: { type: String, default: "" },
		placeholder: { type: String, default: "" },
		stacked: { type: Boolean, default: false },
	},
	emits: ["update:modelValue"],
	setup(props, { emit, slots }) {
		return () =>
			h(InspectorRow, { label: props.label, stacked: props.stacked }, () => [
				h("input", {
					type: "text",
					class: "form-control form-control-sm pfb-insp-input",
					placeholder: props.placeholder,
					value: props.modelValue ?? "",
					onChange: (e) => emit("update:modelValue", e.target.value),
				}),
				slots.default?.(),
			]);
	},
};
