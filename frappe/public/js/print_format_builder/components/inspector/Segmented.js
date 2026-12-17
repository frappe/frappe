import { h, watch } from "vue";
import { useDeskWidget } from "../../composables/useDeskWidget.js";

export default {
	name: "Segmented",
	props: {
		modelValue: { type: [String, Number, Boolean], default: undefined },
		options: { type: Array, required: true },
	},
	emits: ["update:modelValue"],
	setup(props, { emit }) {
		const { host, widget } = useDeskWidget(
			(el) =>
				frappe.ui
					.tab_buttons({
						options: props.options,
						value: props.modelValue,
						size: "sm",
						on_change: (value) => emit("update:modelValue", value),
					})
					.appendTo(el)
					.data("es-tab-buttons"),
			[() => props.options]
		);

		watch(
			() => props.modelValue,
			(value) => {
				const group = widget.value;
				if (group && group.get_value() !== value) group.set_value(value, { silent: true });
			}
		);
		return () => h("div", { ref: host, class: "pfb-seg" });
	},
};
