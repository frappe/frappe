import { h } from "vue";

export function field_menu(matches, highlight, pick, allow_click = false) {
	function option(field, index) {
		function select(event) {
			event.preventDefault();
			pick(field);
		}
		return h("li", { key: field.value }, [
			h(
				"a",
				{
					class: ["dropdown-item", { highlighted: index === highlight }],
					title: field.label,
					href: "#",
					onMousedown: select,
					onClick: allow_click ? select : undefined,
				},
				field.label
			),
		]);
	}
	return h(
		"ul",
		{ class: "dropdown-menu show pfb-tpl-menu" },
		matches.length
			? matches.map(option)
			: [h("li", { class: "dropdown-item text-muted" }, __("No matching field"))]
	);
}
