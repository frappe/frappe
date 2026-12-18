import { h } from "vue";

export function action(icon, title, onClick, attrs = {}) {
	return h("button", {
		class: "es-button",
		"data-size": "xs",
		"data-icon-button": "true",
		"data-variant": "ghost",
		title,
		onClick,
		innerHTML: frappe.utils.icon(icon, "xs"),
		...attrs,
	});
}

export function column_row(input, index, expanded, remove, title, active = false) {
	return h("div", { class: "pfb-col-row" }, [
		h("span", { class: "pfb-col-drag", innerHTML: frappe.utils.icon("grip", "xs") }),
		input,
		action(
			"settings-2",
			title,
			() => (expanded.value = expanded.value === index ? null : index),
			{ "data-variant": expanded.value === index || active ? "subtle" : "ghost" }
		),
		action("x", __("Remove column"), () => remove(index), { "data-theme": "red" }),
	]);
}
