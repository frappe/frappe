<script setup>
import SearchBox from "./SearchBox.vue";
import { evaluate_depends_on_value } from "../utils";
import { ref, computed } from "vue";
import { useStore } from "../store";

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

		if (in_list(frappe.model.layout_fields, df.fieldtype) || df.hidden) {
			return false;
		}
		if (
			df.depends_on &&
			!evaluate_depends_on_value(df.depends_on, store.form.selected_field)
		) {
			return false;
		}

		if (df.read_only_depends_on) {
			df.read_only = evaluate_depends_on_value(
				df.read_only_depends_on,
				store.form.selected_field
			)
				? 1
				: 0;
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
			in_list(frappe.model.no_value_type, store.form.selected_field.fieldtype)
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
</script>

<template>
	<div class="header">
		<SearchBox class="flex-1" v-model="search_text" />
		<button
			class="close-btn btn btn-xs"
			:title="__('Close properties')"
			@click="store.form.selected_field = null"
		>
			<div v-html="frappe.utils.icon('x', 'sm')"></div>
		</button>
	</div>
	<div class="control-data">
		<div v-if="store.form.selected_field">
			<div class="field" v-for="df in docfield_df" :key="df.fieldname">
				<component
					:is="df.fieldtype.replaceAll(' ', '') + 'Control'"
					:args="args"
					:df="df"
					:read_only="store.read_only || df.read_only"
					:value="store.form.selected_field[df.fieldname]"
					v-model="store.form.selected_field[df.fieldname]"
					:data-fieldname="df.fieldname"
					:data-fieldtype="df.fieldtype"
				/>
			</div>
		</div>
	</div>
</template>

<style lang="scss" scoped>
.header {
	display: flex;
	padding: 5px;
	border-bottom: 1px solid var(--border-color);

	.close-btn {
		margin-right: -5px;
	}
}
.control-data {
	height: calc(100vh - 202px);
	overflow-y: auto;
	padding: 8px;

	.field {
		margin: 5px;
		margin-top: 0;
		margin-bottom: 1rem;

		:deep(.form-control:disabled) {
			color: var(--disabled-text-color);
			background-color: var(--disabled-control-bg);
			cursor: default;
		}
	}
}
</style>
