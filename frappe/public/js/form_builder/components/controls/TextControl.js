import { h, computed } from "vue";
import { field_controls, description } from "./shared.js";

export default {
	props: ["df", "value", "read_only", "modelValue"],
	emits: ["update:modelValue"],
	setup(props, { emit, slots }) {
		let height = computed(() => {
			if (props.df.fieldtype == "Small Text") {
				return "150px";
			}
			return "300px";
		});
		return () => {
			const { df, read_only, value } = props;
			return h("div", { class: ["control", { editable: slots.label }] }, [
				slots.label
					? field_controls(slots)
					: h("div", { class: "control-label label" }, __(df.label)),
				h("textarea", {
					style: { height: height.value, maxHeight: df.max_height ?? "" },
					class: "form-control",
					type: "text",
					...(slots.label
						? { readonly: true }
						: {
								value,
								disabled: read_only || df.read_only,
								onInput: (e) => emit("update:modelValue", e.target.value),
						  }),
				}),
				description(df),
			]);
		};
	},
};
