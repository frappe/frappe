import { h, computed } from "vue";
import { description } from "./shared.js";

export default {
	props: ["df", "value", "read_only"],
	emits: ["update:modelValue"],
	setup(props, { emit, slots }) {
		// Get the display value considering both current value and default
		let display_checked = computed(() => {
			// Use current value if explicitly set, otherwise fall back to default
			const value =
				props.value !== undefined && props.value !== null ? props.value : props.df.default;

			// Frappe checkboxes use "1"/"0" strings or 1/0 numbers
			return value === "1" || value === 1;
		});
		return () => {
			const { df, read_only } = props;
			return h(
				"div",
				{
					class: [
						"control frappe-control checkbox builder-checkbox",
						{ editable: slots.label },
					],
				},
				[
					slots.label
						? h("label", { class: "field-controls" }, [
								h("div", { class: "checkbox" }, [
									h("input", {
										type: "checkbox",
										checked: display_checked.value,
										disabled: true,
									}),
									slots.label(),
								]),
								slots.actions?.(),
						  ])
						: h("label", [
								h("input", {
									type: "checkbox",
									checked: display_checked.value,
									disabled: read_only,
									onChange: (e) =>
										emit("update:modelValue", e.target.checked ? 1 : 0),
								}),
								h(
									"span",
									{ class: ["label-area", { reqd: df.reqd }] },
									__(df.label)
								),
						  ]),
					description(df, true),
				]
			);
		};
	},
};
