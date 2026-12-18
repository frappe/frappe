import { h } from "vue";
import Segmented from "./Segmented.js";
import InspectorRow from "./InspectorRow.js";

export default {
	name: "SegmentedRow",
	props: {
		label: { type: String, required: true },
		modelValue: { type: [String, Number, Boolean], default: undefined },
		options: { type: Array, required: true },
	},
	emits: ["update:modelValue"],
	setup(props, { emit }) {
		return () =>
			h(InspectorRow, { label: props.label }, () =>
				h(Segmented, {
					modelValue: props.modelValue,
					options: props.options,
					"onUpdate:modelValue": (v) => emit("update:modelValue", v),
				})
			);
	},
};
