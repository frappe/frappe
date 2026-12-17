import { h, computed } from "vue";
import InspectorRow from "./InspectorRow.js";
import Switch from "./Switch.js";

export default {
	name: "LabelField",
	props: {
		modelValue: { type: String, default: "" },
		label: { type: String, default: () => __("Label") },
		placeholder: { type: String, default: "" },
		show: { type: String, default: undefined },
		showToggle: { type: Boolean, default: false },
		showLabel: { type: String, default: () => __("Show label") },
	},
	emits: ["update:modelValue", "update:show"],
	setup(props, { emit }) {
		let show_on = computed(() => props.show !== "hide");
		function input() {
			return h("input", {
				class: "form-control form-control-sm pfb-insp-input",
				type: "text",
				placeholder: props.placeholder,
				value: props.modelValue,
				onInput: (e) => emit("update:modelValue", e.target.value),
			});
		}
		return () =>
			h("div", { class: "label-field" }, [
				h(InspectorRow, { label: props.label, toggle: props.showToggle }, () =>
					props.showToggle
						? h(Switch, {
								label: props.showLabel,
								modelValue: show_on.value,
								"onUpdate:modelValue": (on) =>
									emit("update:show", on ? "show" : "hide"),
						  })
						: input()
				),
				props.showToggle && show_on.value ? input() : null,
			]);
	},
};
