import { h } from "vue";
import InspectorRow from "./InspectorRow.js";
import ColorInput from "./ColorInput.js";

export default {
	name: "ColorField",
	props: {
		label: { type: String, required: true },
		modelValue: { type: String, default: "" },
		placeholder: { type: String, default: "" },
	},
	emits: ["update:modelValue"],
	setup(props, { emit, slots }) {
		return () =>
			h(InspectorRow, { label: props.label }, () =>
				h("div", { class: "pfb-insp-color" }, [
					h(ColorInput, {
						modelValue: props.modelValue,
						placeholder: props.placeholder,
						"onUpdate:modelValue": (v) => emit("update:modelValue", v),
					}),
					slots.default?.(),
				])
			);
	},
};
