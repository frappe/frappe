import { h } from "vue";
import Autocomplete from "../../../vue-components/Autocomplete.js";
import InspectorRow from "./InspectorRow.js";

export default {
	name: "SelectRow",
	props: {
		label: { type: String, required: true },
		modelValue: { type: String, default: "" },
		options: { type: Array, required: true },
		placeholder: { type: String, default: "" },
	},
	emits: ["update:modelValue"],
	setup(props, { emit }) {
		return () =>
			h(InspectorRow, { label: props.label }, () =>
				h(Autocomplete, {
					class: "pfb-insp-autocomplete",
					options: props.options,
					modelValue: props.modelValue || "",
					placeholder: props.placeholder,
					onSelect: (o) => emit("update:modelValue", o.value),
				})
			);
	},
};
