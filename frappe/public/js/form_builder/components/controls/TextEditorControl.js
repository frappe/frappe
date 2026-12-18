import { h, computed, onMounted, ref } from "vue";
import { preview } from "./shared.js";

export default {
	props: ["df"],
	setup(props, { slots }) {
		let quill = ref(null);
		let quill_control = computed(() => {
			if (!quill.value) return;
			quill.value.innerHTML = "";

			return frappe.ui.form.make_control({
				parent: quill.value,
				df: { ...props.df, hidden: 0 },
				disabled: true,
				render_input: true,
				only_input: true,
			});
		});

		onMounted(() => {
			if (quill.value) quill_control.value;
		});
		return () => preview(props.df, slots, h("div", { ref: quill, class: "quill" }));
	},
};
