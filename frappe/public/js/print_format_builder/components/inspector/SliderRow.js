import { h } from "vue";
import InspectorRow from "./InspectorRow.js";

export default {
	name: "SliderRow",
	props: {
		label: { type: String, required: true },
		modelValue: { type: Number, default: 0 },
		min: { type: Number, default: 20 },
		max: { type: Number, default: 700 },
	},
	emits: ["update:modelValue"],
	setup(props, { emit, slots }) {
		return () =>
			h(InspectorRow, { label: props.label, stacked: true }, () => [
				h("input", {
					class: "pfb-size-slider",
					type: "range",
					min: props.min,
					max: props.max,
					value: props.modelValue,
					onInput: (e) => emit("update:modelValue", Number(e.target.value)),
				}),
				slots.default?.(),
			]);
	},
};
