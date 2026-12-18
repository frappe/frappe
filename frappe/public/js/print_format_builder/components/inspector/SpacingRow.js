import { h } from "vue";
import InspectorRow from "./InspectorRow.js";

export default {
	name: "SpacingRow",
	props: {
		label: { type: String, required: true },
		modelValue: { type: Object, default: null },
	},
	emits: ["update:modelValue"],
	setup(props, { emit }) {
		const sides = ["top", "right", "bottom", "left"];
		const side_labels = {
			top: __("Top"),
			right: __("Right"),
			bottom: __("Bottom"),
			left: __("Left"),
		};

		function set_side(side, v) {
			const n = Math.max(0, parseFloat(v) || 0);
			emit("update:modelValue", {
				top: 0,
				right: 0,
				bottom: 0,
				left: 0,
				...props.modelValue,
				[side]: n,
			});
		}
		return () =>
			h(InspectorRow, { label: props.label, class: "pfb-spacing-row" }, () =>
				h(
					"div",
					{ class: "pfb-spacing-sides" },
					sides.map((side) =>
						h("div", { key: side, class: "pfb-spacing-side" }, [
							h("input", {
								type: "number",
								min: 0,
								step: "any",
								value: props.modelValue?.[side] ?? 0,
								title: side_labels[side],
								onChange: (e) => set_side(side, e.target.value),
							}),
							h("span", side_labels[side].charAt(0)),
						])
					)
				)
			);
	},
};
