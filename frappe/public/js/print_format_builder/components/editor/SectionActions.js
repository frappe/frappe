import { h } from "vue";

export default {
	props: {
		section: { type: Object, required: true },
		size: { type: String, default: "sm" },
	},
	emits: ["remove"],
	setup(props, { emit }) {
		return () =>
			h("button", {
				class: "es-button",
				"data-size": "xs",
				"data-variant": "ghost",
				"data-theme": "red",
				"data-icon-button": "true",
				title: __("Remove section"),
				onClick(e) {
					e.stopPropagation();
					emit("remove");
				},
				innerHTML: frappe.utils.icon("x", props.size),
			});
	},
};
