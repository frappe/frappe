import { useDeskWidget } from "../composables/useDeskWidget.js";
import { h } from "vue";

export default {
	props: {
		icon: { type: String, default: "" },
		title: { type: String, required: true },
		description: { type: String, default: "" },
	},
	setup(props) {
		const { host } = useDeskWidget(
			(el) =>
				frappe.ui
					.empty_state({
						icon: props.icon,
						title: props.title,
						description: props.description,
					})
					.appendTo(el),
			[() => props.icon, () => props.title, () => props.description]
		);
		return () => h("div", { ref: host });
	},
};
