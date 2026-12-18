import { model, title_props } from "./bindings.js";
import { h, computed, inject } from "vue";
import LabelField from "./LabelField.js";
import SegmentedRow from "./SegmentedRow.js";
import InspectorSection from "./InspectorSection.js";
import StepperRow from "./StepperRow.js";
import SpacingRow from "./SpacingRow.js";
import StyleSection from "./StyleSection.js";
import ToggleRow from "./ToggleRow.js";
import ColorField from "./ColorField.js";
import DropdownRow from "./DropdownRow.js";
import VisibilitySection from "./VisibilitySection.js";
import ZoneShowOnRow from "./ZoneShowOnRow.js";
import { set_prop } from "../../utils.js";
import { zone_of } from "../../layout.js";

export default {
	name: "SectionPropertiesPanel",
	setup() {
		const store = inject("$store");
		const selected_section = computed(() => store.selected_section.value);
		const zone = computed(() => zone_of(store.layout.value, selected_section.value));
		const is_zone = computed(() => !!zone.value);

		const spacing_props = [
			{ key: "padding", label: __("Padding") },
			{ key: "margin", label: __("Margin") },
		];
		const grid_opts = [
			{ value: "all", label: __("Both") },
			{ value: "rows", label: __("Rows") },
			{ value: "columns", label: __("Columns") },
		];

		const set = (key, value, fallback) =>
			set_prop(selected_section.value, key, value, fallback);

		function set_columns(n) {
			const columns = selected_section.value.columns;
			if (n === columns.length) return;
			const kept = columns.slice(0, n);
			columns.slice(n).forEach((col) => kept[n - 1].fields.push(...col.fields));
			while (kept.length < n) kept.push({ label: "", fields: [] });
			kept.forEach((col) => delete col.width);
			selected_section.value.columns = kept;
		}

		function toggle_field_borders(on) {
			set("field_borders", on, false);
			if (!on) set("grid_borders", null);
		}
		function layout_rows(section) {
			return [
				h(SegmentedRow, {
					label: __("Columns"),
					modelValue: section.columns.length,
					options: [1, 2, 3, 4].map((n) => ({ value: n, label: n })),
					"onUpdate:modelValue": set_columns,
				}),
				h(SegmentedRow, {
					label: __("Label side"),
					modelValue: section.field_orientation || "top",
					options: [
						{ value: "top", label: __("Top") },
						{ value: "left-right", label: __("Left") },
					],
					"onUpdate:modelValue": (v) => set("field_orientation", v, "top"),
				}),
				h(StepperRow, {
					label: __("Gap"),
					...model(section, "gap", 20),
					step: 4,
					base: 20,
				}),
				is_zone.value ? h(ZoneShowOnRow, { zone: zone.value }) : null,
			];
		}
		function style_rows(section) {
			return [
				h(ColorField, {
					label: __("Background"),
					placeholder: __("Transparent"),
					modelValue: section.background || "",
					"onUpdate:modelValue": (v) => set("background", v),
				}),
				h(StepperRow, {
					label: __("Radius"),
					modelValue: section.radius ?? null,
					placeholder: __("none"),
					allowEmpty: true,
					"onUpdate:modelValue": (v) => set("radius", v),
				}),
				...spacing_props.map((prop) =>
					h(SpacingRow, {
						key: prop.key,
						label: prop.label,
						...model(section, prop.key),
					})
				),
			];
		}
		function border_rows(section) {
			const toggle = h(ToggleRow, {
				label: __("Field borders"),
				modelValue: !!section.field_borders,
				"onUpdate:modelValue": toggle_field_borders,
			});
			if (!section.field_borders) return [toggle];
			return [
				toggle,
				h(DropdownRow, {
					label: __("Grid lines"),
					stacked: true,
					modelValue: section.grid_borders || "all",
					options: grid_opts,
					"onUpdate:modelValue": (v) => set("grid_borders", v, "all"),
				}),
				h(StepperRow, {
					label: __("Cell padding"),
					...model(section, "cell_padding", 8),
					base: 8,
				}),
				h(ColorField, {
					label: __("Border color"),
					modelValue: section.border_color || "",
					"onUpdate:modelValue": (v) => set("border_color", v),
				}),
			];
		}
		return () => {
			const section = selected_section.value;
			return h("div", { class: "pfb-insp-body" }, [
				!is_zone.value
					? h(InspectorSection, { label: __("Label") }, () =>
							h(LabelField, title_props(section, __("Untitled section")))
					  )
					: null,
				h(InspectorSection, { label: __("Layout") }, () => layout_rows(section)),
				...(is_zone.value
					? []
					: [
							h(InspectorSection, { label: __("Style") }, () => style_rows(section)),
							h(InspectorSection, { label: __("Borders"), initOpen: false }, () =>
								border_rows(section)
							),
							h(InspectorSection, { label: __("Print"), initOpen: false }, () =>
								h(ToggleRow, {
									label: __("Keep together"),
									modelValue: !!section.keep_together,
									"onUpdate:modelValue": (v) => set("keep_together", v, false),
								})
							),
							h(
								InspectorSection,
								{ label: __("Custom CSS"), initOpen: false, padded: false },
								() => h(StyleSection, model(section, "custom_style"))
							),
							h(
								InspectorSection,
								{ label: __("Visibility"), initOpen: false, padded: false },
								() => h(VisibilitySection, model(section, "visible_if"))
							),
					  ]),
			]);
		};
	},
};
