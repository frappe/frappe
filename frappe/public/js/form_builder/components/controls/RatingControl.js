import { h, computed, onMounted, ref, watch } from "vue";
import { preview } from "./shared.js";

export default {
	props: ["df"],
	setup(props, { slots }) {
		let rating = ref(null);
		let rating_control = computed(() => {
			if (!rating.value) return;
			rating.value.innerHTML = "";

			return frappe.ui.form.make_control({
				parent: rating.value,
				df: { ...props.df, hidden: 0 },
				disabled: true,
				render_input: true,
				only_input: true,
			});
		});

		onMounted(() => {
			if (rating.value) rating_control.value;
		});

		watch(
			() => props.df.options,
			(value) => {
				if (rating_control.value) {
					rating_control.value.df.options = value;
					rating_control.value?.make_input();
				}
			}
		);
		return () => preview(props.df, slots, h("div", { ref: rating, class: "rating" }));
	},
};
