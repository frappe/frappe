import { h, computed, onMounted, ref } from "vue";
import { preview } from "./shared.js";

export default {
	props: ["df"],
	setup(props, { slots }) {
		let map = ref(null);
		let map_control = computed(() => {
			if (!map.value) return;
			map.value.innerHTML = "";

			return frappe.ui.form.make_control({
				parent: map.value,
				df: { ...props.df, hidden: 0 },
				frm: true,
				disabled: true,
				render_input: true,
			});
		});

		onMounted(() => {
			if (map.value) map_control.value;
		});
		return () => preview(props.df, slots, h("div", { ref: map, class: "map" }));
	},
};
