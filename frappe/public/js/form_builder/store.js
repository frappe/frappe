import { defineStore } from "pinia";
import {
	create_layout,
	scrub_field_names,
	load_doctype_model,
	section_boilerplate,
} from "./utils";
import { computed, nextTick, ref } from "vue";
import { useDebouncedRefHistory, onKeyDown, useActiveElement } from "@vueuse/core";

export const useStore = defineStore("form-builder-store", () => {
	let doctype = ref("");
	let frm = ref(null);
	let doc = ref(null);
	let docfields = ref([]);
	let custom_docfields = ref([]);
	let form = ref({
		layout: {},
		active_tab: null,
		selected_field: null,
	});
	let dirty = ref(false);
	let read_only = ref(false);
	// the host's lock. finish_fetch() resets `read_only` to this, so a fetch cannot unlock
	let force_read_only = ref(false);
	let is_customize_form = ref(false);
	let is_layout_form = ref(false);
	let is_web_form = ref(false);
	// tab hosting the builder, null for callers that do not set one
	let tab_fieldname = ref(null);
	let source_doctype_fields = ref([]);
	// a copy: a break without a fieldname shares its object with the layout, so edits would change it too
	let loaded_fields = [];
	// set by the web form host, which owns what a picked source field carries
	let get_source_field_values = ref(null);
	// set by the web form host, which also filters its fields grid with it
	let is_source_field = ref(null);
	// set by the web form host, which owns the page limit and its message
	let validate_page_limit = ref(null);
	let creates_fields = ref(false);
	let preview = ref(false);
	let drag = ref(false);
	let get_animation = "cubic-bezier(0.34, 1.56, 0.64, 1)";
	let ref_history = ref(null);

	// Properties that DocType Layout can override per-field
	const LAYOUT_OVERRIDE_PROPS = [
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
	];

	// structural rows name no source field, so they carry no fieldname and no options
	const WEB_FORM_STRUCTURAL_FIELDTYPES = ["Section Break", "Column Break", "Page Break"];

	// Getters
	let get_docfields = computed(() => {
		return is_customize_form.value ? custom_docfields.value : docfields.value;
	});

	// read from meta, so a Custom Field an app adds to Web Form Field round-trips too
	let web_form_field_props = computed(() =>
		docfields.value
			.filter((df) => !frappe.model.no_value_type.includes(df.fieldtype))
			.map((df) => df.fieldname)
	);

	let current_tab = computed(() => {
		return form.value.layout.tabs.find((tab) => tab.df.name == form.value.active_tab);
	});

	// not for dragging: a layout form may reorder fields, just not add or remove them.
	// `read_only`, not `force_read_only`, because a preview sets only `read_only`
	const can_edit_layout = computed(() => !read_only.value && !is_layout_form.value);

	const active_element = useActiveElement();
	const not_using_input = computed(
		() =>
			active_element.value?.readOnly ||
			active_element.value?.disabled ||
			(active_element.value?.tagName !== "INPUT" &&
				active_element.value?.tagName !== "TEXTAREA")
	);

	// Actions
	function selected(name) {
		return form.value.selected_field?.name == name;
	}

	function get_df(fieldtype, fieldname = "", label = "") {
		let docfield = is_customize_form.value ? "Customize Form Field" : "DocField";
		let df = frappe.model.get_new_doc(docfield);
		df.name = frappe.utils.get_random(8);
		df.fieldtype = fieldtype;
		df.fieldname = fieldname;
		df.label = label;
		is_customize_form.value && (df.is_custom_field = 1);
		return df;
	}

	function has_standard_field(field) {
		if (!is_customize_form.value) return;
		if (!field.df.is_custom_field) return true;

		let children = {
			"Tab Break": "sections",
			"Section Break": "columns",
			"Column Break": "fields",
		}[field.df.fieldtype];

		if (!children) return false;

		return field[children].some((child) => {
			if (!is_user_generated_field(child)) return true;
			return has_standard_field(child);
		});
	}

	function is_user_generated_field(field) {
		return cint(field.df.is_custom_field && !field.df.is_system_generated);
	}

	function check_removable(field) {
		if (!is_customize_form.value || is_user_generated_field(field)) return;
		if (field.df.is_system_generated) {
			frappe.msgprint(
				__(
					"Cannot delete system generated field <strong>{0}</strong>. You can hide it instead.",
					[__(field.df.label) || field.df.fieldname]
				)
			);
		} else {
			frappe.msgprint(__("Cannot delete standard field. You can hide it if you want"));
		}
		throw "cannot delete standard field";
	}

	// by index, not name, since tab names can change after save
	function get_active_tab_index() {
		if (!form.value.layout?.tabs || !form.value.active_tab) return null;
		return form.value.layout.tabs.findIndex((tab) => tab.df.name === form.value.active_tab);
	}

	// a null, -1 or out-of-range index reads as undefined, so it falls back to the first tab
	function restore_active_tab(previous_index) {
		let tabs = form.value.layout.tabs;
		form.value.active_tab = (tabs[previous_index] ?? tabs[0])?.df.name ?? null;
	}

	// deferred to nextTick so it lands after FormBuilder.vue's layout watcher sets dirty
	function finish_fetch() {
		// Capture dirty state before nextTick so a concurrent frm.dirty() call
		// (e.g. from sync_fields) is not erased by the post-fetch cleanup.
		const was_frm_dirty = !!frm.value.doc.__unsaved;
		nextTick(() => {
			dirty.value = false;
			if (!was_frm_dirty) {
				frm.value.doc.__unsaved = 0;
				// redraw rather than clear, or the doc's own status (Published) goes too
				frm.value.toolbar.set_indicator();
			}
			read_only.value = force_read_only.value;
			preview.value = false;
		});
	}

	async function fetch_for_layout() {
		// Populate DocField meta for the properties panel
		if (!frappe.get_meta("DocField")) {
			await load_doctype_model("DocField");
		}
		docfields.value = frappe.get_meta("DocField").fields;

		// Load source DocType meta
		let source_dt = doctype.value;
		if (!frappe.get_meta(source_dt)) {
			await load_doctype_model(source_dt);
		}
		source_doctype_fields.value = frappe.get_meta(source_dt).fields;

		// Build merged field list: layout row order + overrides merged onto source field defs
		let layout_rows = frm.value.doc.fields || [];
		let merged_fields;
		if (layout_rows.length > 0) {
			merged_fields = layout_rows
				.map((row) => {
					let sf = source_doctype_fields.value.find(
						(f) => f.fieldname === row.fieldname
					);
					if (!sf) return null;
					let copy = JSON.parse(JSON.stringify(sf));
					for (let prop of LAYOUT_OVERRIDE_PROPS) {
						let val = row[prop];
						if (val !== undefined && val !== null && val !== "") {
							copy[prop] = val;
						}
					}
					return copy;
				})
				.filter(Boolean);
		} else {
			merged_fields = JSON.parse(JSON.stringify(source_doctype_fields.value));
		}

		let previous_active_tab_index = get_active_tab_index();

		doc.value = { fields: merged_fields, custom: 1, istable: 0 };
		form.value.layout = get_layout();
		loaded_fields = JSON.parse(JSON.stringify(doc.value.fields || []));

		restore_active_tab(previous_active_tab_index);
		form.value.selected_field = null;

		finish_fetch();

		setup_undo_redo();
	}

	async function fetch_for_web_form() {
		await load_web_form_meta();

		let merged_fields = web_form_rows_to_fields();
		let previous_active_tab_index = get_active_tab_index();

		doc.value = { fields: merged_fields, custom: 1, istable: 0 };
		form.value.layout = get_layout();
		loaded_fields = JSON.parse(JSON.stringify(doc.value.fields || []));
		setup_web_form_pages();

		restore_active_tab(previous_active_tab_index);
		form.value.selected_field = null;

		finish_fetch();

		setup_undo_redo();
	}

	async function load_web_form_meta() {
		if (!frappe.get_meta("Web Form Field")) {
			await load_doctype_model("Web Form Field");
		}
		// copies, so the sort and the panel's edits stay out of the shared meta
		const first = ["label", "fieldtype", "fieldname"];
		const rank = (df) =>
			first.includes(df.fieldname) ? first.indexOf(df.fieldname) : first.length;
		docfields.value = frappe
			.get_meta("Web Form Field")
			.fields.map((df) => ({ ...df }))
			.sort((a, b) => rank(a) - rank(b));

		// not for the properties panel: get_df() builds layout nodes from DocField meta
		if (!frappe.get_meta("DocField")) {
			await load_doctype_model("DocField");
		}

		// not used to build the layout, only so the picker can offer unplaced fields
		let source_dt = frm.value.doc.doc_type;
		if (source_dt && !frappe.get_meta(source_dt)) {
			await load_doctype_model(source_dt);
		}
		source_doctype_fields.value = source_dt
			? frappe.get_meta(source_dt).fields.filter(is_source_field.value)
			: [];
	}

	function web_form_rows_to_fields() {
		// a row added from the grid has no fieldtype yet, so it has no layout node
		let rows = (frm.value.doc.web_form_fields || []).filter((row) => row.fieldtype);

		let fields = rows.map((row) => {
			let df = get_df(row.fieldtype, row.fieldname, row.label);
			// df.name is replaced on save, so the row is tracked separately
			df.web_form_field_row = row.name;

			for (let prop of web_form_field_props.value) {
				if (row[prop] !== undefined) {
					df[prop] = row[prop];
				}
			}

			if (df.fieldtype === "Page Break") {
				df.fieldtype = "Tab Break";
			}

			return df;
		});

		// a Page Break in row 1 is page 1's own, like a DocType's opening Tab Break
		if (fields[0]?.fieldtype !== "Tab Break") {
			fields.unshift(get_df("Tab Break"));
		}

		return fields;
	}

	function setup_web_form_pages() {
		// create_layout() prunes empty sections, leaving a page with no drop target
		form.value.layout.tabs.forEach((tab) => {
			if (!tab.sections.length) tab.sections.push(section_boilerplate());
		});
	}

	function validate_web_form_page_limit() {
		if (is_web_form.value) {
			validate_page_limit.value?.(form.value.layout.tabs.length + 1);
		}
	}

	// a Web Form calls a tab a page; each string stays a whole __() literal so it can be translated
	const tab_text = computed(() =>
		is_web_form.value
			? {
					add: __("Add page"),
					add_title: __("Add new page"),
					remove_title: __("Remove page"),
					delete_title: __("Delete Page", null, "Title of confirmation dialog"),
					delete_button: __("Delete page", null, "Button text"),
					delete_with_fields: __("Delete entire page with fields", null, "Button text"),
					delete_message: __(
						"Are you sure you want to delete the page? All the sections along with fields in the page will be moved to the previous page.",
						null,
						"Confirmation dialog message"
					),
					drop_hint: __("Drag & Drop a section here from another page"),
					move_sections: __("Move sections to new page"),
					move_sections_tooltip: __(
						"Move current and all subsequent sections to a new page"
					),
			  }
			: {
					add: __("Add tab"),
					add_title: __("Add new tab"),
					remove_title: __("Remove tab"),
					delete_title: __("Delete Tab", null, "Title of confirmation dialog"),
					delete_button: __("Delete tab", null, "Button text"),
					delete_with_fields: __("Delete entire tab with fields", null, "Button text"),
					delete_message: __(
						"Are you sure you want to delete the tab? All the sections along with fields in the tab will be moved to the previous tab.",
						null,
						"Confirmation dialog message"
					),
					drop_hint: __("Drag & Drop a section here from another tab"),
					move_sections: __("Move sections to new tab"),
					move_sections_tooltip: __(
						"Move current and all subsequent sections to a new tab"
					),
			  }
	);

	async function fetch() {
		if (is_layout_form.value) return fetch_for_layout();
		if (is_web_form.value) return fetch_for_web_form();

		doc.value = frm.value.doc;
		if (doctype.value.startsWith("new-doctype-") && !doc.value.fields?.length) {
			frappe.model.with_doctype("DocType").then(() => {
				frappe.listview_settings["DocType"].new_doctype_dialog();
			});
			// redirect to /doctype
			frappe.set_route("List", "DocType");
			return;
		}

		if (!get_docfields.value.length) {
			let docfield = is_customize_form.value ? "Customize Form Field" : "DocField";
			if (!frappe.get_meta(docfield)) {
				await load_doctype_model(docfield);
			}
			let df = frappe.get_meta(docfield).fields;
			if (is_customize_form.value) {
				custom_docfields.value = df;
			} else {
				docfields.value = df;
			}
		}

		let previous_active_tab_index = get_active_tab_index();

		form.value.layout = get_layout();
		loaded_fields = JSON.parse(JSON.stringify(doc.value.fields || []));

		restore_active_tab(previous_active_tab_index);

		form.value.selected_field = null;

		nextTick(() => {
			if (!doctype.value.startsWith("new-doctype-")) {
				dirty.value = false;
				frm.value.doc.__unsaved = 0;
				frm.value.page.clear_indicator();
			}
			read_only.value =
				!is_customize_form.value && !frappe.boot.developer_mode && !doc.value.custom;
			preview.value = false;
		});

		setup_undo_redo();
	}

	function is_on_builder_tab() {
		let active_tab = frm.value?.get_active_tab();

		if (!active_tab) return false;

		if (tab_fieldname.value) return active_tab.df.fieldname === tab_fieldname.value;

		return active_tab.label == "Form";
	}

	let undo_redo_keyboard_event = onKeyDown(true, (e) => {
		if (!ref_history.value || read_only.value) return;
		if (is_on_builder_tab() && (e.ctrlKey || e.metaKey)) {
			if (e.key === "z" && !e.shiftKey && ref_history.value.canUndo) {
				ref_history.value.undo();
			} else if (e.key === "z" && e.shiftKey && ref_history.value.canRedo) {
				ref_history.value.redo();
			}
		}
	});

	function setup_undo_redo() {
		// every fetch() lands here; replacing the handle does not stop the old deep watcher
		ref_history.value?.dispose();
		ref_history.value = useDebouncedRefHistory(form, {
			deep: true,
			debounce: 100,
			capacity: 50,
		});

		undo_redo_keyboard_event;
	}

	function validate_fields(fields, is_table) {
		fields = scrub_field_names(fields);
		let error_message = get_condition_error(fields) || "";

		let has_fields = fields.some((df) => {
			return !["Section Break", "Tab Break", "Column Break"].includes(df.fieldtype);
		});

		if (!has_fields) {
			error_message = __("DocType must have atleast one field");
		}

		let not_allowed_in_list_view = ["Attach Image", ...frappe.model.no_value_type];
		if (is_table) {
			not_allowed_in_list_view = not_allowed_in_list_view.filter((f) => f != "Button");
		}

		fields.forEach((df) => {
			// check if fieldname already exist
			let duplicate = fields.filter((f) => f.fieldname == df.fieldname);
			if (duplicate.length > 1) {
				error_message = __("Fieldname {0} appears multiple times", get_field_data(df));
			}

			// Link & Table fields should always have options set
			if (["Link", ...frappe.model.table_fields].includes(df.fieldtype) && !df.options) {
				error_message = __(
					"Options is required for field {0} of type {1}",
					get_field_data(df)
				);
			}

			// Do not allow if field is hidden & required but doesn't have default value
			if (df.hidden && df.reqd && !df.default) {
				error_message = __(
					"{0} cannot be hidden and mandatory without any default value",
					get_field_data(df)
				);
			}

			// In List View is not allowed for some fieldtypes
			if (df.in_list_view && not_allowed_in_list_view.includes(df.fieldtype)) {
				error_message = __(
					"'In List View' is not allowed for field {0} of type {1}",
					get_field_data(df)
				);
			}

			// In Global Search is not allowed for no_value_type fields
			if (df.in_global_search && frappe.model.no_value_type.includes(df.fieldtype)) {
				error_message = __(
					"'In Global Search' is not allowed for field {0} of type {1}",
					get_field_data(df)
				);
			}

			if (df.link_filters === "") {
				delete df.link_filters;
			}

			// check if link_filters format is correct or not
			if (df.link_filters) {
				try {
					let link_filters = JSON.parse(df.link_filters);
				} catch (e) {
					error_message = __(
						"Invalid Filter Format for field {0} of type {1}. Try using filter icon on the field to set it correctly",
						get_field_data(df)
					);
				}
			}
		});

		return error_message;
	}

	function get_field_data(df) {
		let fieldname = `<b>${df.label} (${df.fieldname})</b>`;
		if (!df.label) {
			fieldname = `<b>${df.fieldname}</b>`;
		}
		let fieldtype = `<b>${df.fieldtype}</b>`;
		return [fieldname, fieldtype];
	}

	// frappe.utils.eval logs every error. A TypeError (doc.items.length on an empty doc) is fine,
	// and the second run reads every field as 1, so a name after doc.x && is reached too.
	function is_valid_condition(condition) {
		if (!condition.startsWith("eval:")) return true;
		let run;
		try {
			run = new Function("doc", "parent", `let out = ${condition.slice(5)}; return out`);
		} catch (e) {
			return !(e instanceof SyntaxError);
		}
		let filled = new Proxy({}, { get: (t, key) => (typeof key === "string" ? 1 : undefined) });
		for (let value of [{}, filled]) {
			try {
				run(value, value);
			} catch (e) {
				if (e instanceof ReferenceError) return false;
			}
		}
		return true;
	}

	// a Web Form renames its fields on save, so they are matched by the row they came from
	function get_condition_error(fields) {
		let key = (df) => (is_web_form.value ? df.web_form_field_row : df.name);
		let properties = get_docfields.value.filter((df) =>
			[
				"depends_on",
				"collapsible_depends_on",
				"mandatory_depends_on",
				"read_only_depends_on",
			].includes(df.fieldname)
		);
		let error_message;
		fields.forEach((df) => {
			let saved_df = key(df) && loaded_fields.find((f) => key(f) === key(df));
			properties.forEach((property) => {
				let condition = df[property.fieldname];
				if (
					condition &&
					condition !== saved_df?.[property.fieldname] &&
					!is_valid_condition(condition)
				) {
					// Web Form breaks have no fieldname
					let field = df.fieldname
						? get_field_data(df)[0]
						: `<b>${df.label || __(df.fieldtype)}</b>`;
					error_message = __("Invalid {0} condition for field {1}", [
						__(property.label),
						field,
					]);
				}
			});
		});
		return error_message;
	}

	// callers throw on a string. Returning undefined would save the old fields
	function write_back_error(e) {
		console.error(e);
		return __(
			"Form Builder could not apply the layout: {0}. The save was cancelled, so your changes are not lost. See the browser console for details.",
			[frappe.utils.escape_html(e.message || e)]
		);
	}

	function update_layout_fields() {
		if (!dirty.value && !frm.value.is_new()) return;

		frappe.dom.freeze(__("Saving..."));

		try {
			let form_builder_fields = get_updated_fields();
			let error_message = get_condition_error(form_builder_fields);
			if (error_message) return error_message;
			// Convert to DocType Layout Field rows (fieldname + overrideable props only)
			let layout_rows = form_builder_fields
				.map((field) => {
					if (!field.fieldname) return null;
					let row = { fieldname: field.fieldname };
					for (let prop of LAYOUT_OVERRIDE_PROPS) {
						row[prop] = field[prop] !== undefined ? field[prop] : null;
					}
					return row;
				})
				.filter(Boolean);

			frm.value.set_value("fields", layout_rows);
			return layout_rows;
		} catch (e) {
			return write_back_error(e);
		} finally {
			frappe.dom.unfreeze();
		}
	}

	function update_web_form_fields() {
		// no `|| frm.is_new()`: the grid also writes web_form_fields, and a clean builder
		// must not overwrite rows that Get Fields added
		if (!dirty.value) return;

		frappe.dom.freeze(__("Saving..."));

		try {
			let fields = get_updated_fields();
			let error_message = get_condition_error(fields);
			if (error_message) return error_message;
			let rows = web_form_fields_to_rows(fields);
			frm.value.refresh_field("web_form_fields");
			return rows;
		} catch (e) {
			return write_back_error(e);
		} finally {
			frappe.dom.unfreeze();
		}
	}

	// rows are updated in place: frm.set_value() on a table drops each row's name
	function web_form_fields_to_rows(fields) {
		let parent = frm.value.doc;
		let unclaimed = new Map((parent.web_form_fields || []).map((row) => [row.name, row]));

		let rows = fields.map((df, i) => {
			// a duplicated field carries its source's row, so only the first one claims it
			let row = unclaimed.get(df.web_form_field_row);
			if (row) {
				unclaimed.delete(row.name);
			} else {
				row = frappe.model.add_child(parent, "Web Form Field", "web_form_fields");
			}

			row.idx = i + 1;
			for (let prop of web_form_field_props.value) {
				row[prop] = df[prop] !== undefined ? df[prop] : null;
			}
			if (row.fieldtype === "Tab Break") {
				row.fieldtype = "Page Break";
			}

			if (WEB_FORM_STRUCTURAL_FIELDTYPES.includes(row.fieldtype)) {
				row.fieldname = "";
				row.options = "";
			}

			return row;
		});

		parent.web_form_fields = rows;
		unclaimed.forEach((row) => frappe.model.clear_doc(row.doctype, row.name));

		return rows;
	}

	function update_fields() {
		if (is_layout_form.value) {
			return update_layout_fields();
		}

		if (is_web_form.value) {
			return update_web_form_fields();
		}

		if (!dirty.value && !frm.value.is_new()) return;

		frappe.dom.freeze(__("Saving..."));

		try {
			let fields = get_updated_fields();
			let has_error = validate_fields(fields, doc.value.istable);
			if (has_error) return has_error;
			frm.value.set_value("fields", fields);
			return fields;
		} catch (e) {
			return write_back_error(e);
		} finally {
			frappe.dom.unfreeze();
		}
	}

	function get_updated_fields() {
		let fields = [];
		let idx = 0;
		let new_field_name = is_customize_form.value
			? "new-customize-form-field-"
			: "new-docfield-";

		let layout_fields = JSON.parse(JSON.stringify(form.value.layout.tabs));

		layout_fields.forEach((tab, i) => {
			if ((i == 0 && is_first_tab_updated(tab.df)) || i > 0) {
				idx++;
				tab.df.idx = idx;
				if (tab.df.__unsaved && tab.df.__islocal) {
					tab.df.name = new_field_name + idx;
				}
				fields.push(tab.df);
			}

			tab.sections.forEach((section, j) => {
				// data before section is added
				let fields_copy = JSON.parse(JSON.stringify(fields));
				let old_idx = idx;
				section.has_fields = false;

				// do not consider first section if label is not set
				if ((j == 0 && is_df_updated(section.df, get_df("Section Break"))) || j > 0) {
					idx++;
					section.df.idx = idx;
					if (section.df.__unsaved && section.df.__islocal) {
						section.df.name = new_field_name + idx;
					}
					fields.push(section.df);
				}

				section.columns.forEach((column, k) => {
					// do not consider first column if label is not set
					if (
						(k == 0 && is_df_updated(column.df, get_df("Column Break"))) ||
						k > 0 ||
						column.fields.length == 0
					) {
						idx++;
						column.df.idx = idx;
						if (column.df.__unsaved && column.df.__islocal) {
							column.df.name = new_field_name + idx;
						}
						fields.push(column.df);
					}

					column.fields.forEach((field) => {
						idx++;
						field.df.idx = idx;
						if (field.df.__unsaved && field.df.__islocal) {
							field.df.name = new_field_name + idx;
						}
						fields.push(field.df);
						section.has_fields = true;
					});
				});

				// restore data back to data before section is added.
				if (!section.has_fields) {
					fields = fields_copy || [];
					idx = old_idx;
				}
			});
		});

		return fields;
	}

	function is_first_tab_updated(df) {
		if (!is_web_form.value) {
			return is_df_updated(df, get_df("Tab Break", "", __("Details")));
		}

		// page 1 gets a Page Break row only once it is named or changed
		let blank = get_df("Tab Break");
		return web_form_field_props.value.some((prop) => (df[prop] || "") != (blank[prop] || ""));
	}

	function is_df_updated(df, new_df) {
		let df_copy = JSON.parse(JSON.stringify(df));
		let new_df_copy = JSON.parse(JSON.stringify(new_df));
		delete df_copy.name;
		delete new_df_copy.name;
		return JSON.stringify(df_copy) != JSON.stringify(new_df_copy);
	}

	function get_layout() {
		return create_layout(doc.value.fields);
	}

	// Tab actions
	function add_new_tab(sections = [section_boilerplate()]) {
		validate_web_form_page_limit();

		// Tabs.vue shows an unnamed page as "Page N"
		let label = is_web_form.value ? "" : "Tab " + (form.value.layout.tabs.length + 1);

		let tab = {
			df: get_df("Tab Break", "", label),
			sections,
		};

		form.value.layout.tabs.push(tab);
		activate_tab(tab);
	}

	// the section, column or field being dragged, so the add tab button can open a tab for it
	let dragged_item = null;
	// bumped when a drag opens a tab, so the tab header's queued hover switches do not pull
	// the view off it
	let tabs_added_by_drag = ref(0);

	function start_drag(kind) {
		dragged_item = { kind, origin: current_tab.value };
	}

	function add_tab_for_drag() {
		// once per drag, or a refused tab (page limit) throws again on every dragenter
		if (!dragged_item || dragged_item.tried) return;
		dragged_item.tried = true;

		// a column or field needs a section to land in
		let sections = dragged_item.kind == "section" ? [] : [section_boilerplate()];

		add_new_tab(sections);
		// the reactive tab, as changes through the raw one do not re-render
		dragged_item.new_tab = current_tab.value;
		dragged_item.first_column = sections[0]?.columns[0].df.name;
		tabs_added_by_drag.value++;
	}

	function end_drag() {
		let { kind, origin, new_tab, first_column } = dragged_item;
		dragged_item = null;
		if (!new_tab) return;

		let columns = new_tab.sections[0]?.columns;
		let unused = {
			section: !new_tab.sections.length,
			column: columns?.length == 1,
			field: !columns?.[0].fields.length,
		}[kind];

		if (unused) {
			// the item was dropped elsewhere, so remove the tab it opened
			let tabs = form.value.layout.tabs;
			tabs.splice(tabs.indexOf(new_tab), 1);
			// dropped on another page, so stay there; otherwise go back to where the drag began
			if (form.value.active_tab == new_tab.df.name) form.value.active_tab = origin.df.name;
			form.value.selected_field = null;
		} else if (kind == "column") {
			// the dropped column takes the place of the empty one the tab opened with
			columns.splice(
				columns.findIndex((column) => column.df.name == first_column),
				1
			);
		}
	}

	function activate_tab(tab) {
		form.value.active_tab = tab.df.name;
		form.value.selected_field = tab.df;

		// scroll to active tab
		nextTick(() => {
			$(".tabs .tab.active")[0]?.scrollIntoView({
				behavior: "smooth",
				inline: "center",
				block: "nearest",
			});
		});
	}

	return {
		doctype,
		frm,
		doc,
		form,
		dirty,
		read_only,
		force_read_only,
		is_customize_form,
		is_layout_form,
		can_edit_layout,
		is_web_form,
		tab_fieldname,
		source_doctype_fields,
		get_source_field_values,
		is_source_field,
		validate_page_limit,
		creates_fields,
		preview,
		drag,
		get_animation,
		get_docfields,
		current_tab,
		not_using_input,
		selected,
		get_df,
		has_standard_field,
		is_user_generated_field,
		check_removable,
		fetch,
		validate_fields,
		update_fields,
		get_updated_fields,
		is_df_updated,
		get_layout,
		add_new_tab,
		tabs_added_by_drag,
		start_drag,
		add_tab_for_drag,
		end_drag,
		activate_tab,
		validate_web_form_page_limit,
		tab_text,
	};
});
