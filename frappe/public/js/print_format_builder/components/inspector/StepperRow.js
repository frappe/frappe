import { h } from "vue";
import Stepper from "./Stepper.js";
import InspectorRow from "./InspectorRow.js";

export default {
	name: "StepperRow",
	props: {
		label: { type: String, required: true },
		modelValue: { type: Number, default: null },
		step: { type: Number, default: 1 },
		base: { type: Number, default: 0 },
		min: { type: Number, default: 0 },
		unit: { type: String, default: "" },
		placeholder: { type: String, default: "" },
		allowEmpty: { type: Boolean, default: false },
		decimals: { type: Boolean, default: false },
	},
	emits: ["update:modelValue"],
	setup(props, { emit }) {
		function adjust(delta) {
			const current = props.modelValue ?? props.base;
			const next = props.decimals
				? Math.round((current + delta) * 10) / 10
				: current + delta;
			emit("update:modelValue", Math.max(props.min, next));
		}

		function on_input(v) {
			const n = props.decimals ? Math.round(parseFloat(v) * 10) / 10 : parseInt(v);
			if (isNaN(n)) {
				emit("update:modelValue", props.allowEmpty ? null : 0);
				return;
			}
			emit("update:modelValue", Math.max(props.min, n));
		}
		return () =>
			h(InspectorRow, { label: props.label }, () =>
				h(Stepper, {
					value: props.modelValue ?? "",
					placeholder: props.placeholder,
					unit: props.unit,
					onDecrement: () => adjust(-props.step),
					onIncrement: () => adjust(props.step),
					onInput: on_input,
				})
			);
	},
};
