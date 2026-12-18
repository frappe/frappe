import { h, withDirectives, vShow, ref } from "vue";

export default {
	name: "InspectorSection",
	props: {
		label: { type: String, required: true },
		initOpen: { type: Boolean, default: true },
		padded: { type: Boolean, default: true },
	},
	setup(props, { slots }) {
		const open = ref(props.initOpen);
		return () =>
			h("div", { class: "pfb-insp-section" }, [
				h(
					"div",
					{ class: "pfb-insp-section-head", onClick: () => (open.value = !open.value) },
					[
						h("span", { class: "pfb-insp-section-label" }, props.label),
						h("div", { class: "flex items-center", style: { gap: "8px" } }, [
							slots.head?.(),
							h("span", {
								class: ["pfb-insp-chevron", { collapsed: !open.value }],
								innerHTML: frappe.utils.icon("chevron-down", "xs"),
							}),
						]),
					]
				),
				withDirectives(
					h(
						"div",
						{ class: props.padded ? "pfb-insp-section-body" : "" },
						slots.default?.()
					),
					[[vShow, open.value]]
				),
			]);
	},
};
