import draggable from "vuedraggable";
import Field from "./Field.js";
import SectionActions from "./SectionActions.js";
import SectionSpacingHandles from "./SectionSpacingHandles.js";
import SectionRadiusHandle from "./SectionRadiusHandle.js";
import {
	h,
	withDirectives,
	vModelText,
	vShow,
	computed,
	inject,
	onMounted,
	onUnmounted,
	provide,
	ref,
} from "vue";
import { useColumnResize } from "../../composables/useColumnResize.js";
import { section_menu_options } from "../../composables/useNodeMenu.js";
import { always_has_content } from "../../fieldtypes.js";
import { linked_target } from "../../composables/linkedValues.js";
import {
	DRAG_OPTIONS,
	JUSTIFY_CLASSES,
	parse_inline_style,
	setDragging,
	field_uid,
} from "../../utils.js";

export default {
	props: ["section", "is_header", "zone"],
	setup(props) {
		let store = inject("$store");

		let is_selected = computed(() => store.selected_sections.value.includes(props.section));
		// spacing handles only for a single, sole-selected body section
		let show_spacing_handles = computed(
			() =>
				!props.is_header &&
				is_selected.value &&
				store.selected_sections.value.length === 1 &&
				store.selected_fields.value.length === 0
		);
		// the chrome overlay sits on the section's border box: inset from the container
		// by the section's own margins (the flow-root reserves that space)
		let section_chrome_style = computed(() => {
			const m = props.section.margin || {};
			return {
				top: (m.top || 0) + "px",
				right: (m.right || 0) + "px",
				bottom: (m.bottom || 0) + "px",
				left: (m.left || 0) + "px",
			};
		});
		let preview_doc = computed(() => store.preview_doc.value);
		let is_section_visible = computed(() => store.is_visible(props.section.visible_if));

		let hidden_reason = computed(() => {
			if (!preview_doc.value) return null;
			if (!is_section_visible.value) return __("Hidden by its visibility condition");
			if (!has_content.value) return __("Not printed: no values for this record");
			return null;
		});
		provide("section_hidden_reason", hidden_reason);

		let is_grid = computed(() => !!props.section.field_borders);

		// Mirrors the row layout class print_format.html picks for right-aligned
		// columns; the server computes it for body sections only, never header/footer
		let row_layout = computed(() => {
			if (JUSTIFY_CLASSES[props.section.justify])
				return JUSTIFY_CLASSES[props.section.justify];
			if (props.is_header) return "";
			const cols = props.section.columns || [];
			if (!cols.some((c) => c.align === "right")) return "";
			return cols.length === 1 ? "row-col-right-end" : "row-col-space-between";
		});

		// In preview the gap mirrors the server default (20px unless set, 0 for grid)
		let columns_gap_style = computed(() => {
			if (preview_doc.value) {
				return { gap: is_grid.value ? "0" : `${props.section.gap ?? 20}px` };
			}
			return is_grid.value
				? { gap: "0" }
				: props.section.columns.length > 1 && props.section.gap
				? { gap: props.section.gap + "px" }
				: {};
		});

		let handle_offset = computed(() => {
			if (is_grid.value) return "-4px";
			if (preview_doc.value) return `${-((props.section.gap ?? 20) / 2 + 4)}px`;
			const gap =
				props.section.columns.length > 1 && props.section.gap ? props.section.gap : 0;
			return `${-(gap + 12.5)}px`;
		});

		const { start: start_column_resize } = useColumnResize();

		function start_col_width_resize(e, i) {
			const cols = props.section.columns;
			const handle = e.currentTarget;
			const container = handle.closest(".section-columns");
			const col_els = [...container.children].filter((el) =>
				el.classList.contains("column")
			);
			const total = container.getBoundingClientRect().width;
			const widths = col_els.map((el) => (el.getBoundingClientRect().width / total) * 100);
			const start_x = e.clientX;
			const on_move = (ev) => {
				let delta = ((ev.clientX - start_x) / total) * 100;
				delta = Math.max(10 - widths[i], Math.min(widths[i + 1] - 10, delta));
				cols.forEach((c, j) => (c.width = Math.round(widths[j])));
				cols[i].width = Math.round(widths[i] + delta);
				cols[i + 1].width = Math.round(widths[i + 1] - delta);
			};
			start_column_resize(handle, "col-width-handle--active", on_move);
		}

		function field_has_content(f) {
			if (f.remove) return false;
			const doc = preview_doc.value;
			if (!doc) return true;
			if (!store.is_visible(f.visible_if)) return false;
			if (always_has_content(f)) return true;
			if (f.fieldtype === "Static Text") return !!f.text?.trim();
			if (f.fieldtype === "Typst") return !!f.typst?.trim();
			if (f.fieldtype === "Linked Field") {
				const value =
					store.linked_values.value[linked_target(f, store.meta.value, doc)?.key];
				return value != null && value !== "";
			}
			if (f.fieldtype === "Repeater") return !!(f.source && doc[f.source]?.length);
			if (f.fieldtype === "Table")
				return !!(doc[f.fieldname]?.length && f.table_columns?.length);
			return !!doc[f.fieldname];
		}
		let has_visible_fields = computed(
			() =>
				!props.section.label ||
				props.section.columns.some((col) => col.fields.some((f) => !f.remove))
		);
		let has_content = computed(
			() =>
				!props.section.label ||
				props.section.columns.some((col) => col.fields.some(field_has_content))
		);

		let section_inline_style = computed(() => {
			const style = {};
			if (props.section.background) style.backgroundColor = props.section.background;
			const box_css = (box) =>
				`${box.top || 0}px ${box.right || 0}px ${box.bottom || 0}px ${box.left || 0}px`;
			if (props.section.margin) style.margin = box_css(props.section.margin);
			// In table mode, padding can't be element padding — child cell borders would
			// stop at the content and leave a borderless strip. Instead expose it as
			// per-side vars the grid CSS folds into the edge cells, so the dividers and
			// border wrap the padded box. Non-grid sections keep real padding.
			if (is_grid.value) {
				style["--pfb-cell-pad"] = `${props.section.cell_padding ?? 8}px`;
				if (props.section.border_color)
					style["--pfb-grid-border"] = props.section.border_color;
				const pad = props.section.padding;
				if (pad) {
					style["--pfb-pad-top"] = `${pad.top || 0}px`;
					style["--pfb-pad-right"] = `${pad.right || 0}px`;
					style["--pfb-pad-bottom"] = `${pad.bottom || 0}px`;
					style["--pfb-pad-left"] = `${pad.left || 0}px`;
				}
			} else if (props.section.padding) {
				style.padding = box_css(props.section.padding);
			}
			if (props.section.radius != null) {
				style.borderRadius = `${props.section.radius}px`;
			}
			return { ...style, ...parse_inline_style(props.section.custom_style) };
		});

		function select_section() {
			store.select_section(props.section);
		}

		function select_dropped_field(column, e) {
			const field = column.fields[e.newIndex];
			if (field) store.select_field(field);
			else store.select_section(props.section);
		}

		// Bulk drag: if the grabbed field is part of a multi-selection, snapshot the
		// whole group (document order) at drag start; on drop, Sortable has moved only
		// the grabbed field, so we pull the rest over to sit contiguously around it.
		let drag_group = null;
		function on_field_drag_start(column, e) {
			setDragging(true);
			drag_group = null;
			const dragged = column.fields[e.oldIndex];
			const sel = store.selected_fields.value;
			if (dragged && sel.length > 1 && sel.includes(dragged)) {
				const group = store.ordered_body_fields().filter((f) => sel.includes(f));
				if (group.length > 1 && group.includes(dragged)) drag_group = { dragged, group };
			}
		}
		function on_field_drag_end() {
			setDragging(false);
			if (!drag_group) return;
			const { dragged, group } = drag_group;
			drag_group = null;
			store.reflow_dragged_group(dragged, group);
			store.set_selected(group);
		}

		function remove_section() {
			store.remove_section(props.section);
		}

		const root = ref(null);
		let context_menu = null;
		onMounted(() => {
			context_menu = new frappe.ui.ContextMenu({
				target: root.value,
				options: () =>
					section_menu_options(store, props.section, {
						condition: () => !props.is_header,
					}),
				empty_text: __("Nothing to paste"),
				on_open: () => select_section(),
			});
		});
		onUnmounted(() => context_menu?.destroy());

		function remove_column(index) {
			if (props.section.columns.length <= 1) return;
			props.section.columns.splice(index, 1);
		}
		function remove_button(title, action, extra = "") {
			return h("button", {
				class: ["es-button", extra],
				"data-size": "xs",
				"data-variant": "ghost",
				"data-theme": "red",
				"data-icon-button": "true",
				title,
				onClick(e) {
					e.stopPropagation();
					action();
				},
				innerHTML: frappe.utils.icon("x", "xs"),
			});
		}
		function toolbar() {
			const { section, is_header, zone } = props;
			return h("div", { class: "section-toolbar" }, [
				h("div", { class: "section-toolbar-left" }, [
					!is_header &&
						h("div", {
							class: "drag-handle section-drag-handle",
							title: "Drag to reorder",
							innerHTML: frappe.utils.icon("grip", "sm"),
						}),
					zone &&
						h(
							"span",
							{ class: "es-badge" },
							zone === "header" ? __("Header") : __("Footer")
						),
					withDirectives(
						h("input", {
							class: "input-section-label",
							type: "text",
							placeholder: __("Section Title"),
							"onUpdate:modelValue": (label) => (section.label = label),
						}),
						[[vModelText, section.label]]
					),
				]),
				h("div", { class: "section-toolbar-right" }, [
					!is_header &&
						h(SectionActions, { section, size: "sm", onRemove: remove_section }),
				]),
			]);
		}
		function render_column(column, i) {
			const { section } = props;
			return [
				i > 0 &&
					!preview_doc.value &&
					h("div", { class: "column-divider", key: "divider-" + i }),
				h(
					"div",
					{
						class: ["column", { col: !!preview_doc.value }],
						key: i,
						style: column.width ? { flex: column.width + " 1 0%" } : {},
					},
					[
						i < section.columns.length - 1 &&
							h("div", {
								class: "col-width-handle",
								style: { right: handle_offset.value },
								onPointerdown(e) {
									e.preventDefault();
									e.stopPropagation();
									start_col_width_resize(e, i);
								},
								onMousedown(e) {
									e.preventDefault();
									e.stopPropagation();
								},
								onClick: (e) => e.stopPropagation(),
							}),
						h(
							draggable,
							{
								class: "drag-container",
								modelValue: column.fields,
								"onUpdate:modelValue": (fields) => (column.fields = fields),
								group: "fields",
								animation: 150,
								itemKey: "id",
								filter: "a, input, textarea, select, button, label, summary, [contenteditable], [role='button'], [tabindex]:not(.field--chip):not(.field--preview)",
								preventOnFilter: false,
								emptyInsertThreshold: 8,
								...DRAG_OPTIONS,
								onStart: (e) => on_field_drag_start(column, e),
								onEnd: on_field_drag_end,
								onAdd: (e) => select_dropped_field(column, e),
							},
							{
								item: ({ element }) =>
									h(Field, {
										df: element,
										field_orientation: section.field_orientation,
									}),
							}
						),
						!column.fields.some((f) => !f.remove) &&
							h("div", { class: "empty-drop-zone" }, [
								section.columns.length > 1 &&
									remove_button(
										__("Remove column"),
										() => remove_column(i),
										"empty-col-remove"
									),
								h("div", { class: "empty-drop-zone-hint" }, [
									h("span", __("Drop fields here")),
								]),
							]),
					]
				),
			];
		}
		function select(e) {
			e.stopPropagation();
			select_section();
		}
		return () => {
			const { section } = props;
			return withDirectives(
				h(
					"div",
					{
						ref: root,
						title: hidden_reason.value,
						"data-pfb-section": "",
						"data-section-uid": field_uid(section),
						class: [
							"print-format-section-container",
							{
								"section-container--condition-hidden":
									preview_doc.value &&
									(!is_section_visible.value || !has_content.value),
								"pfb-section-active": is_selected.value,
								"pfb-layer-hover": store.hovered_node.value === section,
								"section--preview": !!preview_doc.value,
							},
						],
						onClick: select,
						onMouseenter: () => (store.hovered_section.value = section),
						onMouseleave: () => (store.hovered_section.value = null),
					},
					[
						h(
							"div",
							{
								class: [
									"print-format-section",
									{
										"section--grid": is_grid.value,
										"section--grid-rows":
											is_grid.value && section.grid_borders === "rows",
										"section--grid-columns":
											is_grid.value && section.grid_borders === "columns",
									},
								],
								style: section_inline_style.value,
								tabindex: "0",
								"aria-label": section.label || __("Untitled section"),
								onClick: select,
								onKeydown(e) {
									if (e.key === "Enter" || e.key === " ") {
										e.preventDefault();
										select_section();
									}
								},
							},
							[
								toolbar(),
								section.label &&
									section.show_label !== "hide" &&
									h(
										"div",
										{ class: "section-title-display section-label" },
										section.label
									),
								h(
									"div",
									{
										class: [
											"section-columns",
											preview_doc.value ? ["row", row_layout.value] : [],
										],
										style: columns_gap_style.value,
									},
									section.columns.flatMap(render_column)
								),
							]
						),
						show_spacing_handles.value &&
							h(
								"div",
								{ class: "pfb-section-chrome", style: section_chrome_style.value },
								[
									h(SectionSpacingHandles, { section, type: "margin" }),
									h(SectionSpacingHandles, { section, type: "padding" }),
									h(SectionRadiusHandle, { target: section }),
								]
							),
						section.page_break &&
							h("div", { class: "page-break-indicator" }, [
								h("span", "— " + __("Page Break") + " —"),
								remove_button(
									__("Remove page break"),
									() => (section.page_break = false)
								),
							]),
					]
				),
				[[vShow, !preview_doc.value || has_visible_fields.value]]
			);
		};
	},
};
