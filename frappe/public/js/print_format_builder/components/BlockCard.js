import { h } from "vue";

export default {
	props: {
		icon: { type: String, required: true },
		name: { type: String, default: "" },
		desc: { type: String, default: "" },
	},
	setup(props, { slots }) {
		return () =>
			h("div", { class: "pfb-block-card" }, [
				h("span", {
					class: "pfb-block-icon",
					innerHTML: frappe.utils.icon(props.icon, "sm"),
				}),
				h("div", { class: "pfb-block-info" }, [
					h("div", { class: "pfb-block-name" }, props.name),
					h("div", { class: "pfb-block-desc text-muted" }, props.desc),
				]),
				slots.action?.(),
			]);
	},
};
