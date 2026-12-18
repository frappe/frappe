import { h } from "vue";
import { STRUCTURAL_TYPES } from "../store.js";

const fieldtype_icon = {
	"Section Break": "rows-2",
	"Column Break": "columns-2",
	"Tab Break": "panel-top",
	Table: "table",
	Link: "link",
	Check: "circle-check",
	Date: "calendar",
	Datetime: "clock",
	Int: "hash",
	Float: "decimals-arrow-right",
	Currency: "circle-dollar-sign",
	Text: "type",
	"Small Text": "type",
	Code: "code",
	Select: "list",
	Attach: "file-up",
	"Attach Image": "image",
};

const toggles = [
	["hidden", __("Toggle Hidden"), __("Hide"), __("Hidden")],
	["reqd", __("Toggle Required"), __("Req"), __("Req"), "red"],
	["read_only", __("Toggle Read Only"), __("RO"), __("RO"), "amber"],
];

export function field_row(store, field) {
	const name = field.fieldname;
	const base = store.base_meta[name] || {};
	const type = base.fieldtype || "";
	const structural = STRUCTURAL_TYPES.has(type);
	return h(
		"div",
		{
			key: name,
			class: [
				"lb-field-row",
				{
					"is-structural": structural,
					"is-hidden-field": field.hidden,
					"is-selected": store.selected_field?.fieldname === name,
				},
			],
			"data-fieldname": name,
			onClick: () => store.select(field),
		},
		[
			h("span", { class: "lb-drag-handle", title: __("Drag to reorder") }, [
				h("span", { innerHTML: frappe.utils.icon("grip-vertical", "xs") }),
			]),
			h("span", {
				class: "lb-field-icon text-muted",
				title: type,
				innerHTML: frappe.utils.icon(fieldtype_icon[type] || "text-cursor-input", "sm"),
			}),
			h("span", { class: "lb-field-label grow" }, [
				h("span", { class: "field-display-label" }, field.label || base.label || name),
				h("span", { class: "text-muted small ms-1" }, "(" + name + ")"),
				...toggles
					.filter(([prop]) => field[prop])
					.map(([, , , label, theme]) =>
						h(
							"span",
							{ class: "es-badge ms-1", "data-size": "sm", "data-theme": theme },
							label
						)
					),
			]),
			h("span", { class: "es-badge lb-field-type", "data-size": "sm" }, type),
			...(structural
				? []
				: toggles.map(([prop, title, label]) =>
						h(
							"label",
							{ class: "lb-toggle", title, onClick: (e) => e.stopPropagation() },
							[
								h("input", {
									type: "checkbox",
									checked: !!field[prop],
									onChange: (e) =>
										store.update_field(name, prop, Number(e.target.checked)),
								}),
								label,
							]
						)
				  )),
		]
	);
}
