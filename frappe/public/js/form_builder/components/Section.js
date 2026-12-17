import { sortable } from "./sortable.js";
import Column from "./Column.js";
import EditableInput from "./EditableInput.js";
import Dropdown from "./Dropdown.js";
import { h, withModifiers, ref, computed } from "vue";
import { useStore } from "../store.js";
import { section_boilerplate, move_children_to_parent, confirm_dialog } from "../utils.js";
import { useMagicKeys, whenever } from "@vueuse/core";

export default {
	props: ["tab", "section"],
	setup(props) {
		const store = useStore();

		// delete/backspace to delete the field
		const { Backspace } = useMagicKeys();
		whenever(Backspace, (value) => {
			if (value && selected.value && store.not_using_input && store.can_edit_layout) {
				remove_section();
			}
		});

		const hovered = ref(false);
		const collapsed = ref(false);
		const selected = computed(() => store.selected(props.section.df.name));
		const column = computed(() => props.section.columns[props.section.columns.length - 1]);

		// section
		function add_section_below() {
			let index = props.tab.sections.indexOf(props.section);
			props.tab.sections.splice(index + 1, 0, section_boilerplate());
		}

		function is_section_empty() {
			return !props.section.columns.some(
				(column) =>
					(store.is_customize_form && !store.is_user_generated_field(column)) ||
					column.fields.length
			);
		}

		function remove_section() {
			store.check_removable(props.section);
			if (store.has_standard_field(props.section)) {
				delete_section();
			} else if (is_section_empty()) {
				delete_section(true);
			} else {
				confirm_dialog(
					__("Delete Section", null, "Title of confirmation dialog"),
					__(
						"Are you sure you want to delete the section? All the columns along with fields in the section will be moved to the previous section.",
						null,
						"Confirmation dialog message"
					),
					() => delete_section(),
					__("Delete section", null, "Button text"),
					() => delete_section(true),
					__("Delete entire section with fields", null, "Button text")
				);
			}
		}

		function delete_section(with_children) {
			let sections = props.tab.sections;
			let index = sections.indexOf(props.section);

			if (!with_children) {
				if (index > 0) {
					let prev_section = sections[index - 1];
					if (!is_section_empty()) {
						// move all columns from current section to previous section
						prev_section.columns = [...prev_section.columns, ...props.section.columns];
					}
				} else if (index == 0 && !is_section_empty()) {
					// create a new section and push columns to it
					sections.unshift({
						df: store.get_df("Section Break"),
						columns: props.section.columns,
						is_first: true,
					});
					index++;
				}
			}

			// remove section
			sections.splice(index, 1);
			store.form.selected_field = null;
		}

		function select_section() {
			if (props.section.df.collapsible) {
				collapsed.value = !collapsed.value;
			}
			store.form.selected_field = props.section.df;
		}

		function move_sections_to_tab() {
			// this bypasses store.add_new_tab(), so repeat its page limit
			store.validate_web_form_page_limit();

			let new_tab = move_children_to_parent(props, "tab", "section", store.form.layout);

			// activate tab
			store.form.active_tab = new_tab;
		}

		// column
		function add_column() {
			props.section.columns.push({
				fields: [],
				df: store.get_df("Column Break"),
			});
		}

		function remove_column(target = column.value) {
			store.check_removable(target);
			if (target.fields.length == 0 || store.has_standard_field(target)) {
				delete_column(false, target);
			} else {
				confirm_dialog(
					__("Delete Column", null, "Title of confirmation dialog"),
					__(
						"Are you sure you want to delete the column? All the fields in the column will be moved to the previous column.",
						null,
						"Confirmation dialog message"
					),
					() => delete_column(false, target),
					__("Delete column", null, "Button text"),
					() => delete_column(true, target),
					__("Delete entire column with fields", null, "Button text")
				);
			}
		}

		function delete_column(with_children, target = column.value) {
			// move all fields to previous column
			let columns = props.section.columns;
			let index = columns.indexOf(target);
			if (index === -1) return;

			if (with_children && index == 0 && columns.length == 1) {
				if (target.fields.length == 0) {
					frappe.msgprint(__("Section must have at least one column"));
					throw "section must have at least one column";
				}

				columns.unshift({
					df: store.get_df("Column Break"),
					fields: [],
					is_first: true,
				});
				index++;
			}

			if (!with_children) {
				if (index > 0) {
					let prev_column = columns[index - 1];
					prev_column.fields = [...prev_column.fields, ...target.fields];
				} else {
					if (target.fields.length == 0) {
						// set next column as first column
						let next_column = columns[index + 1];
						if (next_column) {
							next_column.is_first = true;
						} else {
							frappe.msgprint(__("Section must have at least one column"));
							throw "section must have at least one column";
						}
					} else {
						// create a new column if current column has fields and push fields to it
						columns.unshift({
							df: store.get_df("Column Break"),
							fields: target.fields,
							is_first: true,
						});
						index++;
					}
				}
			}

			// remove column
			columns.splice(index, 1);
			if (index === 0) columns[0].is_first = true;
			store.form.selected_field = null;
		}

		const options = computed(() => {
			let groups = [
				{
					group: __("Section"),
					items: [
						{ label: __("Add section below"), onClick: add_section_below },
						{ label: __("Remove section"), onClick: remove_section },
					],
				},
				{
					group: __("Column"),
					items: [{ label: __("Add column"), onClick: add_column }],
				},
			];

			// add remove column option if there are more than one columns
			if (props.section.columns.length > 1) {
				groups[1].items.push({
					label: __("Remove column"),
					tooltip: __("Remove last column"),
					onClick: remove_column,
				});
			} else if (props.section.columns[0].fields.length) {
				// add remove all fields option if there is only one column and it has fields
				groups[1].items.push({
					label: __("Empty column"),
					tooltip: __("Remove all fields in the column"),
					onClick: () => delete_column(true),
				});
			}

			// add move to tab option if the current section is not the first section
			if (props.tab.sections.indexOf(props.section) > 0) {
				groups[0].items.push({
					label: store.tab_text.move_sections,
					tooltip: store.tab_text.move_sections_tooltip,
					onClick: move_sections_to_tab,
				});
			}

			return groups;
		});

		return () => {
			const { section } = props,
				{ df } = section;
			return h(
				"div",
				{
					class: "form-section-container",
					style: { borderBottom: df.hide_border ? "none" : "" },
				},
				[
					h(
						"div",
						{
							class: [
								"form-section",
								{ hovered: hovered.value, selected: selected.value },
							],
							title: df.fieldname,
							onClick: withModifiers(select_section, ["stop"]),
							onMouseover: withModifiers(() => (hovered.value = true), ["stop"]),
							onMouseout: withModifiers(() => (hovered.value = false), ["stop"]),
						},
						[
							h(
								"div",
								{
									class: [
										"section-header",
										{
											"has-label": df.label || df.collapsible,
											collapsed: collapsed.value,
										},
									],
									hidden: !df.label && store.read_only,
								},
								[
									h("div", { class: "section-label" }, [
										h(EditableInput, {
											text: df.label,
											placeholder: __("Section Title"),
											modelValue: df.label,
											"onUpdate:modelValue": (v) => (df.label = v),
										}),
										df.collapsible
											? h("div", {
													class: "collapse-indicator",
													innerHTML: frappe.utils.icon(
														collapsed.value ? "down" : "up-line",
														"sm"
													),
											  })
											: null,
									]),
									store.can_edit_layout &&
										h(Dropdown, { options: options.value }),
								]
							),
							df.description &&
								h("div", { class: "section-description" }, df.description),
							h(
								"div",
								{
									class: [
										"section-columns",
										{
											hidden: df.collapsible && collapsed.value,
											"has-one-column": section.columns.length === 1,
										},
									],
								},
								[
									sortable(
										store,
										section,
										"columns",
										"section-columns-container",
										({ element }) =>
											h(Column, {
												section,
												column: element,
												onRemove: () => remove_column(element),
												"data-is-user-generated":
													store.is_user_generated_field(element),
											})
									),
								]
							),
						]
					),
				]
			);
		};
	},
};
