import { h, computed, toHandlers } from "vue";
import InspectorSection from "./InspectorSection.js";
import { FIELD_SECTIONS } from "./field_properties.js";
import { useSelectedField } from "./useSelectedField.js";
import { section_of } from "../../layout.js";
import { set_prop } from "../../utils.js";

export default {
	name: "FieldPropertiesPanel",
	setup() {
		const { store, selected_field, selected_fields } = useSelectedField();

		const is_multi = computed(() => store.is_multi_select.value);
		const fields = computed(() =>
			is_multi.value
				? selected_fields.value
				: selected_field.value
				? [selected_field.value]
				: []
		);
		const ctx = {
			set: set_prop,
			get print_format() {
				return store.print_format.value;
			},
			get preview_doc() {
				return store.preview_doc.value;
			},
			inline: (df) => section_of(store.layout.value, df)?.field_orientation === "left-right",
		};

		function visible(rows) {
			if (!fields.value.length) return [];
			return rows.filter(
				(row) =>
					(is_multi.value ? !row.single : !row.multi) &&
					fields.value.every((df) => !row.when || row.when(df, ctx))
			);
		}
		const sections = computed(() =>
			FIELD_SECTIONS.map((sec) => ({
				...sec,
				rows: visible(sec.rows),
				after: visible(sec.after || []),
			})).filter((sec) => sec.rows.length || sec.after.length)
		);

		const MIXED = Symbol("mixed");
		function value(row) {
			const values = fields.value.map((df) => (row.get ? row.get(df, ctx) : df[row.key]));
			return values.every((v) => v === values[0]) ? values[0] : MIXED;
		}
		function row_props(row) {
			const props = row.props ? row.props(fields.value[0], ctx) : {};
			if (row.bare) return props;
			const v = value(row);
			if (v !== MIXED) return { ...props, modelValue: v };
			const mixed = { ...props, modelValue: row.mixed ?? "" };
			if (row.component.props?.placeholder) mixed.placeholder = __("Mixed");
			return mixed;
		}
		function each(fn) {
			return (v) => fields.value.forEach((df) => fn(df, v, ctx));
		}
		function row_listeners(row) {
			if (row.bare) return {};
			const listeners = {
				"update:modelValue": each(row.set || ((df, v) => set_prop(df, row.key, v))),
			};
			for (const [event, fn] of Object.entries(row.on || {})) listeners[event] = each(fn);
			return listeners;
		}
		function render_row(row) {
			return h(row.component, {
				key: row.key,
				...row_props(row),
				...toHandlers(row_listeners(row)),
			});
		}
		return () =>
			h("div", { class: "pfb-insp-body" }, [
				...sections.value.map((sec) =>
					h(
						InspectorSection,
						{
							key: sec.key,
							label: sec.label(),
							initOpen: sec.init_open !== false,
							padded: false,
						},
						() => [
							sec.rows.length
								? h(
										"div",
										{ class: "pfb-insp-section-body" },
										sec.rows.map(render_row)
								  )
								: null,
							...sec.after.map(render_row),
						]
					)
				),
				is_multi.value
					? h("div", { class: "pfb-insp-section-body" }, [
							h(
								"button",
								{
									class: "es-button pfb-bulk-remove",
									"data-variant": "subtle",
									"data-theme": "red",
									onClick: () => store.remove_selection(),
								},
								__("Remove selected")
							),
					  ])
					: null,
			]);
	},
};
