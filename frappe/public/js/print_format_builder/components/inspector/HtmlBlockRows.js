import { h, computed } from "vue";
import { strip_unsafe_html } from "../../utils.js";
import { open_html_editor } from "../../composables/useHtmlEditorDialog.js";
import { useSelectedField } from "./useSelectedField.js";

export default {
	name: "HtmlBlockRows",
	setup() {
		const { store, selected_field } = useSelectedField();
		const preview = computed(() => strip_unsafe_html(selected_field.value?.html || ""));

		function edit() {
			open_html_editor({
				title: __("Edit HTML"),
				initial_html: selected_field.value?.html || "",
				doctype: store.meta.value?.name,
				docname: store.preview_doc_name.value,
				global_variables: store.layout.value?.global_variables,
				on_save: (html) => (selected_field.value.html = html),
			});
		}
		return () => [
			selected_field.value.html
				? h("div", { class: "pfb-html-preview", innerHTML: preview.value })
				: h("div", { class: "pfb-insp-hint text-muted" }, __("No HTML content yet.")),
			h("button", { class: "es-button", "data-size": "xs", onClick: edit }, [
				h("span", { innerHTML: frappe.utils.icon("pencil", "xs") }),
				" " + __("Edit HTML"),
			]),
		];
	},
};
