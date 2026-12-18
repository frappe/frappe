import { h } from "vue";

export default {
	name: "StyleSection",
	props: ["modelValue", "label"],
	emits: ["update:modelValue"],
	setup(props, { emit }) {
		return () =>
			h("div", { class: "pfb-style-body" }, [
				props.label ? h("span", { class: "pfb-style-label" }, props.label) : null,
				h("textarea", {
					class: "form-control form-control-sm pfb-style-input",
					rows: 4,
					spellcheck: false,
					placeholder: "border: 1px solid #e5e7eb;\npadding: 6px;",
					value: props.modelValue,
					onInput: (e) => emit("update:modelValue", e.target.value),
				}),
				props.modelValue?.includes("{")
					? h(
							"span",
							{ class: "pfb-insp-hint text-muted" },
							__(
								"Only CSS properties go here. Put rules with selectors in Print Settings, under Custom CSS."
							)
					  )
					: null,
			]);
	},
};
