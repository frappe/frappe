import SearchBox from "./SearchBox.js";
import { evaluate_depends_on_value } from "../utils.js";
import { h, resolveDynamicComponent, ref, computed } from "vue";
import { useStore } from "../store.js";

export default {
	setup() {
		let store = useStore();

		let search_text = ref("");
		let args = computed(() =>
			["Table", "Table MultiSelect"].includes(store.form.selected_field?.fieldtype)
				? { is_table_field: 1 }
				: {}
		);

		const LAYOUT_OVERRIDE_PROPS = new Set([
			"label",
			"hidden",
			"reqd",
			"read_only",
			"default",
			"description",
			"depends_on",
			"mandatory_depends_on",
			"read_only_depends_on",
			"bold",
			"allow_in_quick_entry",
			"in_list_view",
			"in_standard_filter",
			"translatable",
		]);

		const WEB_FORM_LAYOUT_PROPS = ["label", "description", "hidden", "depends_on"];
		const WEB_FORM_VISIBLE_PROPS_BY_FIELDTYPE = {
			"Tab Break": WEB_FORM_LAYOUT_PROPS,
			"Section Break": WEB_FORM_LAYOUT_PROPS,
			"Column Break": WEB_FORM_LAYOUT_PROPS,
		};

		// Copies: the filter below rewrites some definitions for the panel, and a computed that
		// writes what it reads re-runs itself without end.
		const panel_docfields = computed(() => store.get_docfields.map((df) => ({ ...df })));

		let docfield_df = computed(() => {
			let fields = panel_docfields.value.filter((df) => {
				// Layout mode: only show overrideable properties
				if (store.is_layout_form && !LAYOUT_OVERRIDE_PROPS.has(df.fieldname)) {
					return false;
				}

				const web_form_props =
					store.is_web_form &&
					WEB_FORM_VISIBLE_PROPS_BY_FIELDTYPE[store.form.selected_field.fieldtype];
				if (web_form_props && !web_form_props.includes(df.fieldname)) {
					return false;
				}

				if (frappe.model.layout_fields.includes(df.fieldtype) || df.hidden) {
					return false;
				}
				if (
					df.depends_on &&
					!evaluate_depends_on_value(df.depends_on, store.form.selected_field)
				) {
					return false;
				}

				if (df.fieldname === "fetch_from") {
					df.fieldtype = "Fetch From";
				}

				// the grid fills this Select's options, the builder has none
				if (store.is_web_form && df.fieldname === "fieldname") {
					df.fieldtype = "Data";
					df.read_only = 1;
				}

				if (
					["fetch_from", "fetch_if_empty"].includes(df.fieldname) &&
					frappe.model.no_value_type.includes(store.form.selected_field.fieldtype)
				) {
					return false;
				}

				if (df.fieldname === "reqd" && store.form.selected_field.fieldtype === "Check") {
					return false;
				}

				if (df.fieldname === "options") {
					df.fieldtype = "Small Text";
					df.options = "";

					if (
						["Table MultiSelect", "Table", "Link"].includes(
							store.form.selected_field.fieldtype
						)
					) {
						df.fieldtype = "Link";
						df.options = "DocType";
					}
					if (
						store.form.selected_field.fieldtype === "Data" &&
						!store.form.selected_field.is_virtual
					) {
						df.fieldtype = "Select";
						df.options = ["", "Email", "Name", "Phone", "URL", "Barcode", "IBAN"];
					}
					if (store.form.selected_field.fieldtype === "Vue Component") {
						df.fieldtype = "Select";
						df.options = ["", ...frappe.boot.ui_islands];
					}

					const FIELD_DESCRIPTIONS = {
						Select: __("Enter list of Options, each on a new line."),
						Currency: __(
							"Enter the fieldname of the currency field or a cached value (e.g. Company:company:default_currency)."
						),
					};
					const fieldtype = store.form.selected_field?.fieldtype;
					df.description = FIELD_DESCRIPTIONS[fieldtype] || "";
				}

				if (search_text.value) {
					if (
						df.label.toLowerCase().includes(search_text.value.toLowerCase()) ||
						df.fieldname.toLowerCase().includes(search_text.value.toLowerCase())
					) {
						return true;
					}
					return false;
				}
				return true;
			});
			return [...fields];
		});

		return () => {
			const field = store.form.selected_field;
			return [
				h("div", { class: "header" }, [
					h(SearchBox, {
						class: "flex-1",
						modelValue: search_text.value,
						"onUpdate:modelValue": (v) => (search_text.value = v),
					}),
					h(
						"button",
						{
							class: "close-btn btn btn-xs",
							title: __("Close properties"),
							onClick: () => (store.form.selected_field = null),
						},
						[h("div", { innerHTML: frappe.utils.icon("x", "sm") })]
					),
				]),
				h("div", { class: "control-data" }, [
					field &&
						h(
							"div",
							docfield_df.value.map((df) =>
								h("div", { class: "field", key: df.fieldname }, [
									h(
										resolveDynamicComponent(
											df.fieldtype.replaceAll(" ", "") + "Control"
										),
										{
											args: args.value,
											df,
											read_only: store.read_only,
											value: field[df.fieldname],
											modelValue: field[df.fieldname],
											"onUpdate:modelValue": (v) =>
												(field[df.fieldname] = v),
											"data-fieldname": df.fieldname,
											"data-fieldtype": df.fieldtype,
										}
									),
								])
							)
						),
				]),
			];
		};
	},
};
