import { h, inject } from "vue";
import DropdownRow from "./DropdownRow.js";
import { set_prop } from "../../utils.js";

export default {
	name: "ZoneShowOnRow",
	props: {
		zone: { type: String, required: true },
	},
	setup(props) {
		const { layout } = inject("$store");

		const options = [
			{ value: "", label: __("As in Print Settings") },
			{ value: "every_page", label: __("Every page") },
			{ value: "first_page", label: __("First page only") },
			{ value: "last_page", label: __("Last page only") },
			{ value: "after_first_page", label: __("Every page but the first") },
		];
		return () =>
			h(DropdownRow, {
				label: __("Show on"),
				modelValue: layout.value[props.zone]?.show_on || "",
				options,
				"onUpdate:modelValue": (value) =>
					set_prop(layout.value[props.zone], "show_on", value),
			});
	},
};
