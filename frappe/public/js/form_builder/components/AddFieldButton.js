import { useStore } from "../store.js";
import { clone_field } from "../utils.js";
import { createPopper } from "@popperjs/core";
import {
	h,
	Teleport,
	withModifiers,
	computed,
	inject,
	defineAsyncComponent,
	ref,
	watch,
} from "vue";
import { onClickOutside } from "@vueuse/core";

const Autocomplete = defineAsyncComponent(() => import("./Autocomplete.js"));

export default {
	props: {
		column: {
			type: Object,
			default: null,
		},
		field: {
			type: Object,
			default: null,
		},
		tooltip: {
			type: String,
			default: __("Add field"),
		},
	},

	setup(props, { slots, expose }) {
		const store = useStore();
		const autocomplete_area = inject("autocomplete_area");

		const selected = computed(() => {
			let fieldname = props.field ? props.field.df.name : props.column.df.name;
			return store.selected(fieldname);
		});

		const show = ref(false);

		const is_source_field_picker = computed(() => store.is_web_form && !store.creates_fields);
		const fields = computed(() => {
			if (is_source_field_picker.value) return unplaced_source_fields();

			let fieldtypes = store.is_web_form
				? web_form_fieldtypes()
				: frappe.model.all_fieldtypes;
			let fields = fieldtypes
				.filter((df) => {
					if (frappe.model.layout_fields.includes(df)) {
						return false;
					}
					return true;
				})
				.map((df) => {
					let out = { label: __(df), value: df };
					return out;
				});
			return [...fields];
		});

		const add_field_btn_ref = ref(null);
		const autocomplete_ref = ref(null);
		watch(show, (visible, _, onCleanup) => {
			if (!visible) return;
			const stop = onClickOutside(add_field_btn_ref, () => (show.value = false), {
				ignore: [autocomplete_ref],
			});
			onCleanup(stop);
		});

		function setupPopper() {
			return createPopper(add_field_btn_ref.value, autocomplete_ref.value, {
				placement: "bottom-start",
				modifiers: [{ name: "offset", options: { offset: [0, 4] } }],
			});
		}

		function toggle_fieldtype_options() {
			show.value = !show.value;
		}

		function add_new_field(field) {
			let value = field?.value;

			if (!value) return;

			let df;
			if (is_source_field_picker.value) {
				// the picker offers the source doctype's own fields, so `value` is a fieldname
				let source_df = store.source_doctype_fields.find((f) => f.fieldname === value);
				if (!source_df) return;

				// the same values Get Fields writes, checked against the fields already placed
				let values = store.get_source_field_values(source_df, [
					...placed_fieldnames(),
					value,
				]);
				df = store.get_df(values.fieldtype, values.fieldname, values.label);
				Object.assign(df, values);
			} else {
				df = store.get_df(value);
			}

			let new_field = {
				df,
				table_columns: [],
			};

			let cloned_field = clone_field(new_field);

			// insert new field after current field
			let index = 0;
			if (props.field) {
				index = props.column.fields.indexOf(props.field);
			}
			props.column.fields.splice(index + 1, 0, cloned_field);
			store.form.selected_field = cloned_field.df;
			show.value = false;
		}

		function placed_fieldnames() {
			let fieldnames = [];
			for (let tab of store.form.layout.tabs) {
				for (let section of tab.sections) {
					for (let column of section.columns) {
						fieldnames.push(...column.fields.map((field) => field.df.fieldname));
					}
				}
			}
			return fieldnames;
		}

		function web_form_fieldtypes() {
			return frappe.meta
				.get_docfield("Web Form Field", "fieldtype")
				.options.split("\n")
				.filter((fieldtype) => fieldtype !== "Page Break");
		}

		// the source doctype's fields that are not on the canvas yet
		function unplaced_source_fields() {
			let placed = new Set(placed_fieldnames());

			return store.source_doctype_fields
				.filter(
					(df) =>
						!frappe.model.layout_fields.includes(df.fieldtype) &&
						!placed.has(df.fieldname)
				)
				.map((df) => ({
					// Autocomplete sorts on label, and a doctype's fields need not have one
					label: __(df.label) || frappe.unscrub(df.fieldname),
					value: df.fieldname,
				}));
		}

		watch(selected, (val) => {
			if (!val) show.value = false;
		});

		expose({ open: toggle_fieldtype_options });

		return () =>
			h(
				"button",
				{
					ref: add_field_btn_ref,
					class: "add-field-btn btn btn-xs btn-icon",
					title: props.tooltip,
					onClick: withModifiers(toggle_fieldtype_options, ["stop"]),
				},
				[
					slots.default?.() ?? __("Add field"),
					show.value &&
						h(Teleport, { to: autocomplete_area.value }, [
							h("div", { class: "autocomplete", ref: autocomplete_ref }, [
								h(Autocomplete, {
									setupPopper,
									options: fields.value,
									onChange: add_new_field,
									placeholder: is_source_field_picker.value
										? __("Search fields...")
										: __("Search fieldtypes..."),
								}),
							]),
						]),
				]
			);
	},
};
