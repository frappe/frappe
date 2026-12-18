import { h } from "vue";
import SliderRow from "./SliderRow.js";

export default {
	name: "SizeRow",
	props: {
		label: { type: String, required: true },
		modelValue: { type: String, default: "" },
		fallback: { type: Number, default: 200 },
		min: { type: Number, default: 20 },
		max: { type: Number, default: 700 },
		placeholder: { type: String, default: "" },
	},
	emits: ["update:modelValue"],
	setup(props, { emit }) {
		return () =>
			h(
				SliderRow,
				{
					label: props.label,
					min: props.min,
					max: props.max,
					modelValue: parseFloat(props.modelValue) || props.fallback,
					"onUpdate:modelValue": (v) => emit("update:modelValue", v + "px"),
				},
				() =>
					props.placeholder
						? h("span", { class: "pfb-insp-hint text-muted" }, props.placeholder)
						: null
			);
	},
};
