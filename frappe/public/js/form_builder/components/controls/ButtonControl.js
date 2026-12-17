import { h, computed } from "vue";
import { description } from "./shared.js";

export default {
	props: ["df", "value"],
	setup(props, { slots }) {
		const button_class = computed(() => {
			const color_map = {
				Default: "btn-default",
				Primary: "btn-primary",
				Info: "btn-info",
				Success: "btn-success",
				Warning: "btn-warning",
				Danger: "btn-danger",
			};
			const color = props.df.button_color ?? "Default";

			return `btn btn-xs ${color_map[color] || color_map.Default}`;
		});
		return () =>
			h(
				"div",
				{ class: "control frappe-control editable", "data-fieldtype": props.df.fieldtype },
				[
					h("div", { class: "field-controls" }, [
						props.df.fieldtype === "Heading"
							? h("h4", { class: "mb-0" }, slots.label?.())
							: h("button", { class: button_class.value }, slots.label?.()),
						slots.actions?.(),
					]),
					description(props.df),
				]
			);
	},
};
