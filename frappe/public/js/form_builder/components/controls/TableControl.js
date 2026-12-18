import { get_table_columns, load_doctype_model } from "../../utils.js";
import { computedAsync } from "@vueuse/core";
import { h } from "vue";
import { field_controls, description } from "./shared.js";

export default {
	props: ["df", "is-customize-form"],
	setup(props, { slots }) {
		let table_columns = computedAsync(async () => {
			let doctype = props.df.options;
			if (!doctype) return [];
			if (!frappe.get_meta(doctype)) {
				await load_doctype_model(doctype);
			}
			let child_doctype = frappe.get_meta(doctype);
			return get_table_columns(props.df, child_doctype);
		}, []);

		function open_new_child_doctype_dialog() {
			let is_custom = props.isCustomizeForm;
			frappe.model.with_doctype("DocType").then(() => {
				frappe.listview_settings["DocType"].new_doctype_dialog({ is_child: 1, is_custom });
			});
		}
		return () =>
			h("div", { class: "control editable builder-table" }, [
				field_controls(slots),
				props.df.fieldtype === "Table" &&
					h(
						"div",
						{ class: "table-controls row no-gutters", style: { opacity: 1 } },
						table_columns.value.map(([tf, size], key) =>
							h(
								"div",
								{ class: "table-column", style: { width: size * 10 + "%" }, key },
								[h("div", { class: "table-field ellipsis" }, __(tf.label))]
							)
						)
					),
				h("div", { class: "grid-empty text-center", style: { height: "unset" } }, [
					h("img", {
						src: "/assets/frappe/images/ui-states/grid-empty-state.svg",
						alt: __("Grid Empty State"),
						class: "grid-empty-illustration",
					}),
					!table_columns.value.length
						? h(
								"button",
								{
									class: "btn btn-xs btn-secondary",
									onClick: open_new_child_doctype_dialog,
								},
								__("Create Child Doctype")
						  )
						: h("p", __("No Data")),
				]),
				description(props.df, true),
			]);
	},
};
