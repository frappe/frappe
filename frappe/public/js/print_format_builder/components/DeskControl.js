import { h, onMounted, ref, watch } from "vue";

export default {
	props: {
		df: { type: Object, required: true },
		modelValue: { type: [String, Array], default: "" },
	},
	emits: ["update:modelValue"],
	setup(props, { emit }) {
		const host = ref(null);
		let control = null;

		onMounted(() => {
			control = frappe.ui.form.make_control({
				parent: host.value,
				df: {
					...props.df,
					change: () => emit("update:modelValue", control.get_value() || ""),
				},
				render_input: true,
				only_input: true,
				with_link_btn: !!props.df.with_link_btn,
			});
			control.set_value(props.modelValue || "");
		});

		watch(
			() => props.modelValue,
			(value) => {
				if (control && (control.get_value() || "") !== (value || ""))
					control.set_value(value || "");
			}
		);
		return () => h("div", { class: "pfb-desk-control", ref: host });
	},
};
