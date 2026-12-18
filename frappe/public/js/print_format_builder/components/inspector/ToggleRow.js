import { h } from "vue";
import InspectorRow from "./InspectorRow.js";
import Switch from "./Switch.js";

export default {
	name: "ToggleRow",
	props: {
		label: { type: String, default: "" },
		modelValue: { type: Boolean, default: false },
	},
	emits: ["update:modelValue"],
	setup(props, { emit }) {
		return () =>
			h(InspectorRow, { label: props.label, toggle: true }, () =>
				h(Switch, {
					label: props.label,
					modelValue: props.modelValue,
					"onUpdate:modelValue": (v) => emit("update:modelValue", v),
				})
			);
	},
};
