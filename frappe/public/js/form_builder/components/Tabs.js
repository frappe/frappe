import Section from "./Section.js";
import EditableInput from "./EditableInput.js";
import { useStore } from "../store.js";
import { section_boilerplate, confirm_dialog } from "../utils.js";
import { sortable } from "./sortable.js";
import { h, withModifiers, ref, computed } from "vue";
import { useMagicKeys, whenever } from "@vueuse/core";

export default {
	setup() {
		const store = useStore();

		// delete/backspace to delete the field
		const { Backspace } = useMagicKeys();
		whenever(Backspace, (value) => {
			if (value && selected.value && store.not_using_input && store.can_edit_layout) {
				remove_tab(store.current_tab, "", true);
			}
		});

		const dragged = ref(false);
		const selected = computed(() => store.selected(store.current_tab.df.name));
		const has_tabs = computed(() => store.form.layout.tabs.length > 1);
		// a Web Form names the page the author is on from page 1; a DocType only grows a strip
		// once it has two tabs
		const has_tab_strip = computed(() => has_tabs.value || store.is_web_form);
		// a Web Form always has page 1, so its only page cannot be deleted
		const can_remove_tab = computed(() => !store.is_web_form || has_tabs.value);
		store.form.active_tab = store.form.layout.tabs[0].df.name;

		function activate_tab(tab) {
			store.activate_tab(tab);
		}

		function drag_over(tab) {
			// a drag that opens a new tab on the way to the add button cancels these switches
			let count = store.tabs_added_by_drag;
			!dragged.value &&
				setTimeout(() => {
					if (count === store.tabs_added_by_drag) store.form.active_tab = tab.df.name;
				}, 500);
		}

		function add_new_tab() {
			store.add_new_tab();
		}

		function add_new_section() {
			let section = section_boilerplate();
			store.current_tab.sections.push(section);
			store.form.selected_field = section.df;
		}

		function is_tab_empty(tab) {
			// check if sections have columns and it contains fields
			return !tab.sections.some((section) =>
				section.columns.some((column) => column.fields.length)
			);
		}

		function remove_tab(tab, event, force = false) {
			// is remove_tab_btn is not visible then return
			if (!event?.currentTarget?.offsetParent && !force) return;

			// page 1 always exists. The header hides its delete button, but Backspace bypasses that
			if (store.is_web_form && store.form.layout.tabs.length === 1) return;

			store.check_removable(tab);
			if (store.has_standard_field(tab)) {
				delete_tab(tab);
			} else if (is_tab_empty(tab)) {
				delete_tab(tab, true);
			} else {
				confirm_dialog(
					store.tab_text.delete_title,
					delete_tab_message(tab),
					() => delete_tab(tab),
					store.tab_text.delete_button,
					() => delete_tab(tab, true),
					store.tab_text.delete_with_fields
				);
			}
		}

		function delete_tab(tab, with_children) {
			let tabs = store.form.layout.tabs;
			let index = tabs.indexOf(tab);

			if (!with_children) {
				if (index > 0) {
					let prev_tab = tabs[index - 1];
					if (!is_tab_empty(tab)) {
						// move all sections from current tab to previous tab
						prev_tab.sections = [...prev_tab.sections, ...tab.sections];
					}
				} else if (store.is_web_form) {
					// no previous page, so move the fields forward into page 2
					let next_tab = tabs[1];
					if (!is_tab_empty(tab)) {
						next_tab.sections = [...tab.sections, ...next_tab.sections];
					}
				} else {
					// create a new tab and push sections to it
					tabs.unshift({
						df: store.get_df("Tab Break", "", __("Details")),
						sections: tab.sections,
						is_first: true,
					});
					index++;
				}
			}

			// remove tab
			tabs.splice(index, 1);

			// activate previous tab
			let prev_tab_index = index == 0 ? 0 : index - 1;
			store.form.active_tab = tabs[prev_tab_index].df.name;
			store.form.selected_field = null;
		}

		// page 1 has no previous page, so its fields move forward instead (see delete_tab)
		function delete_tab_message(tab) {
			if (store.is_web_form && store.form.layout.tabs.indexOf(tab) === 0) {
				return __(
					"Are you sure you want to delete the page? All the sections along with fields in the page will be moved to the next page.",
					null,
					"Confirmation dialog message"
				);
			}

			return store.tab_text.delete_message;
		}

		// an unnamed Web Form page shows its position
		function page_number_label(index) {
			if (store.is_web_form) return __("Page {0}", [index + 1]);
		}

		function tab_button({ element, index }) {
			const { df } = element;
			return h(
				"div",
				{
					class: ["tab", { active: store.form.active_tab === df.name }],
					title: df.fieldname,
					"data-is-user-generated": store.is_user_generated_field(element),
					onClick: withModifiers(() => activate_tab(element), ["stop"]),
					onDragstart: () => (dragged.value = true),
					onDragend: () => (dragged.value = false),
					onDragover: () => drag_over(element),
				},
				[
					h(EditableInput, {
						text: df.label,
						placeholder: page_number_label(index) || __("Tab Label"),
						empty_label: page_number_label(index),
						modelValue: df.label,
						"onUpdate:modelValue": (v) => (df.label = v),
					}),
					!store.is_layout_form &&
						can_remove_tab.value &&
						h(
							"button",
							{
								class: "remove-tab-btn btn btn-xs",
								title: store.tab_text.remove_title,
								onClick: withModifiers((e) => remove_tab(element, e), ["stop"]),
								hidden: store.read_only,
							},
							[h("div", { innerHTML: frappe.utils.icon("x", "xs") })]
						),
				]
			);
		}
		return () => [
			has_tab_strip.value &&
				h("div", { class: "tab-header" }, [
					sortable(store, store.form.layout, "tabs", "tabs", tab_button),
					h(
						"div",
						{
							class: "tab-actions",
							hidden: !store.can_edit_layout,
							onDragenter: store.add_tab_for_drag,
						},
						[
							h(
								"button",
								{
									class: "new-tab-btn btn btn-xs flex items-center gap-1",
									title: store.tab_text.add_title,
									onClick: add_new_tab,
								},
								[
									h("span", { innerHTML: frappe.utils.icon("plus", "xs") }),
									store.tab_text.add,
								]
							),
						]
					),
				]),
			h(
				"div",
				{ class: "tab-contents" },
				store.form.layout.tabs.map((tab, i) =>
					h(
						"div",
						{
							class: [
								"tab-content",
								{ active: store.form.active_tab === tab.df.name },
							],
							key: i,
						},
						[
							sortable(
								store,
								tab,
								"sections",
								"tab-content-container",
								({ element }) =>
									h(Section, {
										tab,
										section: element,
										"data-is-user-generated":
											store.is_user_generated_field(element),
									})
							),
							h("div", { class: "empty-tab", hidden: !store.can_edit_layout }, [
								has_tabs.value && h("div", store.tab_text.drop_hint),
								has_tabs.value && h("div", __("OR")),
								h(
									"button",
									{ class: "btn btn-default btn-sm", onClick: add_new_section },
									__("Add a new section")
								),
							]),
						]
					)
				)
			),
		];
	},
};
