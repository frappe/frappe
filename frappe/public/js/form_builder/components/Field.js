import EditableInput from "./EditableInput.js";
import { useStore } from "../store.js";
import { clone_field } from "../utils.js";
import { h, resolveDynamicComponent, withModifiers, ref, computed, onMounted } from "vue";
import AddFieldButton from "./AddFieldButton.js";
import { useMagicKeys, whenever } from "@vueuse/core";

export default {
	props: ["column", "field"],
	setup(props) {
		const store = useStore();

		const add_field_ref = ref(null);

		// cmd/ctrl + shift + n to open the add field autocomplete
		const { ctrl_shift_n, Backspace } = useMagicKeys();
		whenever(ctrl_shift_n, (value) => {
			if (value && selected.value && store.can_edit_layout) {
				add_field_ref.value.open();
			}
		});

		// delete/backspace to delete the field
		whenever(Backspace, (value) => {
			if (value && selected.value && store.not_using_input && store.can_edit_layout) {
				remove_field();
			}
		});

		const label_input = ref(null);
		const hovered = ref(false);
		const selected = computed(() => store.selected(props.field.df.name));
		const component = computed(() => {
			return props.field.df.fieldtype.replaceAll(" ", "") + "Control";
		});

		function remove_field() {
			store.check_removable(props.field);
			let index = props.column.fields.indexOf(props.field);
			props.column.fields.splice(index, 1);
			store.form.selected_field = null;
		}

		function duplicate_field() {
			let duplicate_field = clone_field(props.field);

			if (store.is_customize_form) {
				duplicate_field.df.is_custom_field = 1;
				duplicate_field.df.is_system_generated = 0;
			}

			if (duplicate_field.df.label) {
				duplicate_field.df.label = duplicate_field.df.label + " Copy";
			}
			duplicate_field.df.fieldname = "";
			duplicate_field.df.__islocal = 1;
			duplicate_field.df.__unsaved = 1;
			duplicate_field.df.owner = frappe.session.user;

			delete duplicate_field.df.creation;
			delete duplicate_field.df.modified;
			delete duplicate_field.df.modified_by;

			// push duplicate_field after props.field in the same column
			let index = props.column.fields.indexOf(props.field);
			props.column.fields.splice(index + 1, 0, duplicate_field);
			store.form.selected_field = duplicate_field.df;
		}

		function make_dialog(frm) {
			frm.dialog = new frappe.ui.Dialog({
				title: __("Set Filters"),
				fields: [
					{
						fieldtype: "HTML",
						fieldname: "filter_area",
					},
				],
				primary_action: () => {
					let filter_doctype = get_filter_doctype();
					let filters = frm.filter_group.get_filters().map((filter) => {
						// filter_group component requires options and frm.set_query requires fieldname so storing both
						filter[0] = filter_doctype;
						return filter;
					});

					props.field.df.link_filters = JSON.stringify(filters);
					store.form.selected_field = props.field.df;
					frm.dialog.hide();
				},
				primary_action_label: __("Apply"),
			});

			if (frm.doctype === "Customize Form") {
				let current_doctype = frm.doc.doc_type;
				let fieldname = props.field.df.fieldname;
				let property = "link_filters";
				let property_setter_id = current_doctype + "-" + fieldname + "-" + property;

				frappe.db.exists("Property Setter", property_setter_id).then((exits) => {
					if (exits) {
						frm.dialog.set_secondary_action_label(__("Reset To Default"));
						frm.dialog.set_secondary_action(() => {
							frappe.call({
								method: "frappe.custom.doctype.customize_form.customize_form.get_link_filters_from_doc_without_customisations",
								args: {
									doctype: current_doctype,
									fieldname: fieldname,
								},
								callback: function (r) {
									if (r.message) {
										props.field.df.link_filters = r.message;

										frm.filter_group.clear_filters();
										add_existing_filter(frm, props.field.df);
										// hide the secondary action button
										frm.dialog.get_secondary_btn().addClass("hidden");
									}
								},
							});
						});
					}
				});
			}
		}

		function make_filter_area(frm, doctype) {
			frm.filter_group = new frappe.ui.FilterGroup({
				parent: frm.dialog.get_field("filter_area").$wrapper,
				doctype: doctype,
				on_change: () => {},
			});
		}

		function add_existing_filter(frm, df) {
			if (df.link_filters) {
				let filters = JSON.parse(df.link_filters);
				if (filters) {
					frm.filter_group.add_filters_to_filter_group(filters);
				}
			}
		}

		function get_filter_doctype() {
			return props.field.df.fieldtype === "Attachment Gallery"
				? "File"
				: props.field.df.options;
		}

		function edit_filters() {
			const field_doctype = get_filter_doctype();

			if (!field_doctype) {
				frappe.throw({
					message: __("Please select a DocType in options before setting filters"),
					title: __("DocType Missing"),
				});
			}

			const { frm } = store;

			make_dialog(frm);
			make_filter_area(frm, field_doctype);
			frappe.model.with_doctype(field_doctype, () => {
				frm.dialog.show();
				add_existing_filter(frm, props.field.df);
			});
		}

		function is_filter_applied() {
			if (props.field.df.link_filters) {
				try {
					if (JSON.parse(props.field.df.link_filters).length > 0) {
						return "btn-filter-applied";
					}
				} catch (error) {
					return "";
				}
			}
		}

		function open_child_doctype() {
			if (!props.field?.df?.options) return;
			window.open(`/desk/doctype/${props.field.df.options}`, "_blank");
		}

		onMounted(() => selected.value && label_input.value.focus_on_label());

		function action_button(icon, title, onClick, extraClass) {
			return h("button", { class: ["btn btn-xs btn-icon", extraClass], title, onClick }, [
				h("div", { innerHTML: frappe.utils.icon(icon, "sm") }),
			]);
		}
		function render_label() {
			const { df } = props.field;
			return h("div", { class: "field-label" }, [
				h(EditableInput, {
					ref: label_input,
					text: df.label,
					placeholder: __("Label"),
					empty_label: __("No Label") + " (" + df.fieldtype + ")",
					modelValue: df.label,
					"onUpdate:modelValue": (v) => (df.label = v),
				}),
				df.documentation_url &&
					h("div", { class: "help-icon", innerHTML: frappe.utils.icon("info", "xs") }),
				df.reqd ? h("div", { class: "reqd-asterisk" }, "*") : null,
			]);
		}
		function render_actions() {
			const { column, field } = props,
				{ df } = field;
			return h("div", { class: "field-actions", hidden: store.read_only }, [
				!store.is_web_form &&
					["Attachment Gallery", "Link"].includes(df.fieldtype) &&
					action_button("funnel", undefined, edit_filters, is_filter_applied()),
				!store.is_layout_form &&
					h(AddFieldButton, { ref: add_field_ref, column, field }, () =>
						h("div", { innerHTML: frappe.utils.icon("plus", "sm") })
					),
				!store.is_layout_form &&
					!store.is_web_form &&
					action_button(
						"copy",
						__("Duplicate field"),
						withModifiers(duplicate_field, ["stop"])
					),
				df.fieldtype === "Table" &&
					df.options &&
					action_button(
						"external-link",
						__("Edit the {0} Doctype", [df.options]),
						open_child_doctype
					),
				!store.is_layout_form &&
					action_button("x", __("Remove field"), withModifiers(remove_field, ["stop"])),
			]);
		}
		return () => {
			const { df } = props.field;
			return h(
				"div",
				{
					class: ["field", selected.value ? "selected" : hovered.value ? "hovered" : ""],
					title: df.fieldname,
					onClick: withModifiers(() => (store.form.selected_field = df), ["stop"]),
					onMouseover: withModifiers(() => (hovered.value = true), ["stop"]),
					onMouseout: withModifiers(() => (hovered.value = false), ["stop"]),
				},
				[
					h(
						resolveDynamicComponent(component.value),
						{
							df,
							"is-customize-form": store.is_customize_form,
							"data-fieldname": df.fieldname,
							"data-fieldtype": df.fieldtype,
						},
						{ label: render_label, actions: render_actions }
					),
				]
			);
		};
	},
};
