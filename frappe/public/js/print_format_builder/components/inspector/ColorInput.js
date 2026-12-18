import { h, ref, watch, onMounted } from "vue";
import { mountColorControl } from "./useColorControl.js";

export default {
	name: "ColorInput",
	props: {
		modelValue: { type: String, default: "" },
		placeholder: { type: String, default: "" },
		fieldname: { type: String, default: "color" },
	},
	emits: ["update:modelValue"],
	setup(props, { emit }) {
		const host = ref(null);
		let control = null;

		onMounted(() => {
			control = mountColorControl(host.value, {
				value: props.modelValue || "",
				placeholder: props.placeholder || __("Default"),
				fieldname: props.fieldname,
				onChange(value) {
					if ((props.modelValue ?? "") !== value) emit("update:modelValue", value);
				},
			});
		});

		watch(
			() => props.modelValue,
			(value) => {
				if (control && (control.get_value() || "") !== (value || "")) {
					control.set_value(value || "");
				}
			}
		);
		return () => h("div", { ref: host, class: "pfb-insp-color-input" });
	},
};
