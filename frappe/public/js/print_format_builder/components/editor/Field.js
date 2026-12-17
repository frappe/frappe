import { h, withDirectives, vShow, computed, inject, onMounted, onUnmounted, ref } from "vue";
import FieldPreview from "./FieldPreview.js";
import FieldChip from "./FieldChip.js";
import SectionRadiusHandle from "./SectionRadiusHandle.js";
import { field_uid } from "../../utils.js";
import { useFieldRoot } from "./useFieldRoot.js";
import { field_menu_options } from "../../composables/useNodeMenu.js";

export default {
	props: ["df", "field_orientation"],
	setup(props) {
		const store = inject("$store");
		const section_hidden_reason = inject("section_hidden_reason", null);
		const chip = ref(null);

		const preview_doc = computed(() => store.preview_doc.value);
		const is_selected = computed(
			() =>
				store.selected_field.value === props.df ||
				store.selected_fields.value.includes(props.df)
		);
		const is_field_visible = computed(() => store.is_visible(props.df.visible_if));
		// a table draws its own frame, so it takes the same corner handle a section has
		const show_radius_handle = computed(
			() =>
				!!preview_doc.value &&
				props.df.fieldtype === "Table" &&
				is_selected.value &&
				store.selected_fields.value.length <= 1
		);
		const { preview_root, preview_data_attr } = useFieldRoot(props, preview_doc);

		function select_field(e) {
			if (e && e.shiftKey && !e.metaKey && !e.ctrlKey) {
				store.select_field_range(props.df);
				return;
			}
			const additive = !!(e && (e.metaKey || e.ctrlKey));
			store.select_field(props.df, additive);
			if (!additive && props.df.fieldtype !== "HTML") chip.value?.edit();
		}
		function kbd_select(e) {
			if (e && e.shiftKey && !e.metaKey && !e.ctrlKey) {
				store.select_field_range(props.df);
				return;
			}
			store.select_field(props.df, !!(e.metaKey || e.ctrlKey));
		}

		const root = ref(null);
		let context_menu = null;
		// the section under this field binds its own menu, and the event bubbles there

		onMounted(() => {
			context_menu = new frappe.ui.ContextMenu({
				target: root.value,
				options: () => field_menu_options(store, props.df),
				on_open: (e) => {
					e.stopPropagation();
					store.select_field(props.df);
				},
			});
		});
		onUnmounted(() => context_menu?.destroy());
		return () => {
			const { df, field_orientation } = props;
			const preview = preview_doc.value;
			return withDirectives(
				h(
					"div",
					{
						ref: root,
						class: [
							preview ? preview_root.value.classes : "field field--chip",
							{
								"field--selected": is_selected.value,
								"field--layer-hover": store.hovered_node.value === df,
								"field--preview": !!preview,
								"field--condition-hidden": preview && !is_field_visible.value,
							},
						],
						style: preview ? preview_root.value.style : undefined,
						"data-fieldname": preview_data_attr(df.fieldname),
						"data-fieldtype": preview_data_attr(df.fieldtype),
						"data-field-uid": field_uid(df),
						title: section_hidden_reason?.value || df.label || df.fieldname,
						"aria-label": df.label || df.fieldname,
						tabindex: "0",
						onClick(e) {
							e.stopPropagation();
							select_field(e);
						},
						onMouseenter: () => (store.hovered_field.value = df),
						onMouseleave: () => (store.hovered_field.value = null),
						onKeydown(e) {
							if (e.key === "Enter" || e.key === " ") {
								e.preventDefault();
								kbd_select(e);
							}
						},
					},
					preview
						? [
								h(FieldPreview, { df }),
								show_radius_handle.value &&
									h(SectionRadiusHandle, { target: df, prop: "table_radius" }),
						  ]
						: [h(FieldChip, { ref: chip, df, field_orientation })]
				),
				[[vShow, !df.remove]]
			);
		};
	},
};
