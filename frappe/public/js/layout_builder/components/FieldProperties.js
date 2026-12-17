import { h } from "vue";
import { OVERRIDE_PROPS } from "../store.js";

function property_input(store, field, prop) {
	const key = prop.fieldname;
	const update = (value) => store.update_field(field.fieldname, key, value);
	if (prop.fieldtype === "Check") {
		return h("label", { class: "prop-check-label" }, [
			h("input", {
				type: "checkbox",
				checked: !!field[key],
				onChange: (e) => update(Number(e.target.checked)),
			}),
			h("span", __(prop.label)),
		]);
	}
	const multiline = prop.fieldtype === "Small Text";
	return [
		h("label", { class: "prop-label" }, __(prop.label)),
		h(multiline ? "textarea" : "input", {
			...(multiline ? { rows: 2 } : { type: "text" }),
			class: "form-control form-control-sm",
			value: field[key] || "",
			placeholder: prop.description ? __(prop.description) : "",
			onChange: (e) => update(e.target.value),
		}),
	];
}

export function field_properties(store) {
	const field = store.selected_field;
	const name = field.fieldname;
	const type = store.base_meta[name]?.fieldtype;
	return h("div", { class: "layout-builder-props" }, [
		h("div", { class: "props-header" }, [
			h("div", { class: "props-title" }, [
				h("strong", field.label || name),
				h("span", { class: "text-muted small ms-1" }, "(" + name + ")"),
			]),
			h(
				"button",
				{
					class: "btn btn-xs btn-default",
					title: __("Close"),
					onClick: () => store.deselect(),
				},
				[h("span", { innerHTML: frappe.utils.icon("x", "xs") })]
			),
		]),
		h(
			"div",
			{ class: "props-body" },
			OVERRIDE_PROPS.filter((prop) => prop.fieldname !== "reqd" || type !== "Check").map(
				(prop) =>
					h("div", { key: prop.fieldname, class: "prop-row" }, [
						property_input(store, field, prop),
					])
			)
		),
	]);
}
