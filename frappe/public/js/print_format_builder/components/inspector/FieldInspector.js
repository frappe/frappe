import { h, computed, inject } from "vue";
import { zone_label } from "../../layout.js";
import LetterHeadZoneInspector from "./LetterHeadZoneInspector.js";
import SectionPropertiesPanel from "./SectionPropertiesPanel.js";
import RepeaterFieldInspector from "./RepeaterFieldInspector.js";
import TableFieldInspector from "./TableFieldInspector.js";
import FieldPropertiesPanel from "./FieldPropertiesPanel.js";
import VersionHistory from "../VersionHistory.js";
import PrintSettingsPanel from "../PrintSettingsPanel.js";

export default {
	name: "FieldInspector",
	setup() {
		let store = inject("$store");
		let { open: show_history } = store.versions;

		function save_named_version() {
			frappe.prompt(
				{ fieldname: "label", fieldtype: "Data", label: __("Version name"), reqd: 1 },
				({ label }) => store.versions.save(label),
				__("Save version"),
				__("Save")
			);
		}
		let { letterhead, layout, print_format } = store;

		let selected_field = computed(() => store.selected_field.value);
		let selected_count = computed(
			() => store.selected_fields.value.length + store.selected_sections.value.length
		);
		let is_multi_select = computed(() => store.is_multi_select.value);
		let selected_section = computed(() => store.selected_section.value);
		let selected_letterhead = computed(() => store.selected_letterhead.value);
		let selected_lh_footer = computed(() => store.selected_lh_footer.value);
		let has_selection = computed(
			() =>
				selected_field.value ||
				selected_section.value ||
				selected_letterhead.value ||
				selected_lh_footer.value
		);

		let snippet_kind = computed(() => {
			if (is_multi_select.value) return "";
			if (selected_field.value) return "Field";
			const section = selected_section.value;
			if (section && section !== layout.value?.header && section !== layout.value?.footer) {
				return "Section";
			}
			return "";
		});
		let is_table_field = computed(() => selected_field.value?.fieldtype === "Table");
		let is_repeater_field = computed(() => selected_field.value?.fieldtype === "Repeater");

		let inspector_kind = computed(() => {
			if (is_multi_select.value) return __("Selection");
			if (selected_lh_footer.value) return __("Letter Head");
			if (selected_letterhead.value) return __("Letter Head");
			if (selected_field.value) {
				if (selected_field.value.fieldtype === "Table") return __("Table");
				if (selected_field.value.fieldtype === "Repeater") return __("Custom Table");
				return __("Field");
			}
			if (selected_section.value) return __("Section");
			return __("Canvas");
		});

		let inspector_subtitle = computed(() => {
			if (is_multi_select.value) {
				return store.selected_sections.value.length
					? __("{0} items", [selected_count.value])
					: __("{0} fields", [selected_count.value]);
			}
			if (selected_lh_footer.value) return __("Footer");
			if (selected_letterhead.value) return letterhead.value?.name || "";
			if (selected_field.value) {
				const df = selected_field.value;
				if (df.fieldtype === "Repeater") {
					return (
						df.label ||
						(df.source
							? frappe.meta.get_label(print_format.value.doc_type, df.source)
							: "")
					);
				}
				if (df.custom) return df.label || __(df.fieldtype);
				return frappe.meta.get_label(print_format.value.doc_type, df.fieldname);
			}
			if (selected_section.value) {
				return (
					selected_section.value.label ||
					zone_label(layout.value, selected_section.value) ||
					__("Untitled section")
				);
			}
			return "";
		});
		function icon_button(icon, title, onClick) {
			return h("button", {
				class: "es-button",
				"data-size": "xs",
				"data-variant": "ghost",
				"data-icon-button": "true",
				title,
				onClick,
				innerHTML: frappe.utils.icon(icon, "sm"),
			});
		}
		function header() {
			const history = show_history.value;
			return h("div", { class: "pfb-inspector-head" }, [
				h("div", { class: "pfb-inspector-title" }, [
					h(
						"span",
						{ class: "pfb-inspector-kind" },
						history ? __("Version history") : inspector_kind.value
					),
					!history && inspector_subtitle.value
						? h("span", { class: "pfb-inspector-name" }, inspector_subtitle.value)
						: null,
				]),
				history
					? h("div", { class: "pfb-inspector-actions" }, [
							icon_button(
								"bookmark-plus",
								__("Save a named version"),
								save_named_version
							),
							icon_button("x", __("Close"), () => store.versions.close()),
					  ])
					: snippet_kind.value
					? icon_button("bookmark-plus", __("Save as snippet"), () =>
							store.prompt_snippet(
								selected_field.value || selected_section.value,
								snippet_kind.value
							)
					  )
					: null,
			]);
		}
		function panel() {
			if (show_history.value) return h(VersionHistory);
			if (!has_selection.value)
				return h("div", { class: "pfb-insp-body" }, [h(PrintSettingsPanel)]);
			if (selected_lh_footer.value)
				return h(LetterHeadZoneInspector, { key: "footer", zone: "footer" });
			if (selected_letterhead.value)
				return h(LetterHeadZoneInspector, { key: "header", zone: "header" });
			if (is_multi_select.value) return h(FieldPropertiesPanel, { key: "multi" });
			if (is_table_field.value) return h(TableFieldInspector);
			if (is_repeater_field.value) return h(RepeaterFieldInspector);
			if (selected_field.value) return h(FieldPropertiesPanel, { key: "single" });
			if (selected_section.value) return h(SectionPropertiesPanel);
		}
		return () =>
			h("div", { class: "pfb-inspector", onClick: (e) => e.stopPropagation() }, [
				show_history.value || has_selection.value ? header() : null,
				panel(),
			]);
	},
};
