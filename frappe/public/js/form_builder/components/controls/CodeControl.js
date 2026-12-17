import { h, computed, onMounted, ref, watch } from "vue";
import { preview } from "./shared.js";

export default {
	props: ["df", "read_only", "modelValue"],
	emits: ["update:modelValue"],
	setup(props, { emit, slots }) {
		let code = ref(null);
		let code_control = ref(null);
		let update_control = ref(true);

		let content = computed({
			get: () => props.modelValue,
			set: (value) => emit("update:modelValue", value),
		});

		onMounted(() => {
			if (code.value) {
				code_control.value = frappe.ui.form.make_control({
					parent: code.value,
					df: {
						...props.df,
						fieldtype: "Code",
						hidden: 0,
						read_only: props.read_only,
						change: () => {
							if (update_control.value) {
								content.value = code_control.value.get_value();
							}
							update_control.value = true;
						},
					},
					value: content.value,
					disabled: Boolean(slots.label) || props.read_only,
					render_input: true,
					only_input: Boolean(slots.label),
				});
			}
		});

		watch(
			() => content.value,
			(value) => {
				update_control.value = false;
				code_control.value?.set_value(value ?? "");
			}
		);

		watch(
			() => props.df.max_height,
			(value) => {
				if (code_control.value) {
					code_control.value.ace_editor_target.css("max-height", value);
				}
			}
		);
		return () =>
			slots.label
				? preview(props.df, slots, h("div", { ref: code }))
				: h("div", { class: "control", ref: code });
	},
};
