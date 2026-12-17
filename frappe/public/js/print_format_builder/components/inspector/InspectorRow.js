import { h } from "vue";

export default {
	name: "InspectorRow",
	props: {
		label: { type: String, default: "" },
		stacked: { type: Boolean, default: false },
		toggle: { type: Boolean, default: false },
	},
	setup(props, { slots }) {
		return () =>
			h(
				"div",
				{
					class: [
						"pfb-insp-row",
						{
							"pfb-insp-row--col": props.stacked,
							"pfb-insp-row--toggle": props.toggle,
						},
					],
				},
				[
					h("span", { class: "pfb-insp-label" }, slots.label?.() ?? props.label),
					slots.default?.(),
				]
			);
	},
};
