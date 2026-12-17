import { h } from "vue";

export default {
	name: "Switch",
	props: {
		label: { type: String, default: "" },
		modelValue: { type: Boolean, default: false },
	},
	emits: ["update:modelValue"],
	setup(props, { emit }) {
		return () =>
			h("label", { class: "switch-control", title: props.label }, [
				h("span", { class: "input-area" }, [
					h("input", {
						type: "checkbox",
						role: "switch",
						"aria-label": props.label,
						checked: props.modelValue,
						onChange: (e) => emit("update:modelValue", e.target.checked),
					}),
				]),
				h("span", { class: "switch-visual", "aria-hidden": "true" }, [
					h("span", { class: "switch-thumb" }),
				]),
			]);
	},
};
