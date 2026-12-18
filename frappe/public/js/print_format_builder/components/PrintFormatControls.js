import draggable from "vuedraggable";
import { is_block, is_printable_docfield } from "../fieldtypes.js";
import {
	DRAG_OPTIONS,
	clone_plain,
	freshen_field,
	get_table_columns,
	pluck,
	setDragging,
	FIELD_PLUCK_KEYS,
} from "../utils.js";
import BlockCard from "./BlockCard.js";
import EmptyState from "./EmptyState.js";
import { column_of, zone_label as zone_label_of, zone_of, zones } from "../layout.js";
import { field_menu_options, section_menu_options } from "../composables/useNodeMenu.js";
import {
	h,
	withDirectives,
	vModelText,
	vShow,
	computed,
	onMounted,
	onUnmounted,
	nextTick,
	ref,
	watch,
	inject,
} from "vue";

export default {
	setup() {
		// state
		let search_text = ref("");
		let search_input = ref(null);

		// ── tab definitions ───────────────────────────────────────
		const TAB_STORE_KEY = "pfb_active_tab";
		const tabs = computed(() => [
			{ id: "fields", label: __("Fields") },
			{ id: "layers", label: __("Layers") },
			{ id: "blocks", label: __("Blocks") },
			{ id: "library", label: __("Library") },
		]);

		// A stale tab id would render an empty sidebar, so fall back to the first tab
		function restore_tab() {
			const saved = localStorage.getItem(TAB_STORE_KEY);
			return tabs.value.some((t) => t.id === saved) ? saved : tabs.value[0].id;
		}
		let activeTab = ref(restore_tab());

		function focus_search() {
			activeTab.value = "fields";
			nextTick(() => search_input.value?.focus());
		}

		// store
		let store = inject("$store");
		let { meta, layout, print_format, letterhead } = store;

		// ── blocks tab items ──────────────────────────────────────
		const section_blocks = [
			{
				label: __("Section"),
				fieldname: "section",
				icon: "layout-template",
				desc: __("A new area to place fields in"),
			},
			{
				label: __("Page Break"),
				fieldname: "page_break",
				icon: "scissors-line-dashed",
				desc: __("Force a new page"),
			},
		];

		const draggable_blocks = computed(() => [
			...(print_format.value?.pdf_generator === "Typst"
				? [
						{
							label: __("Typst"),
							fieldname: "typst_block",
							fieldtype: "Typst",
							typst: "",
							custom: 1,
							icon: "code",
							desc: __("Raw Typst markup"),
						},
				  ]
				: [
						{
							label: __("Custom HTML"),
							fieldname: "custom_html",
							fieldtype: "HTML",
							html: "",
							custom: 1,
							icon: "code",
							desc: __("Raw HTML or Jinja template"),
						},
				  ]),
			{
				label: __("Spacer"),
				fieldname: "spacer",
				fieldtype: "Spacer",
				custom: 1,
				height: 10,
				icon: "minus",
				desc: __("Vertical whitespace"),
			},
			{
				label: __("Divider"),
				fieldname: "divider",
				fieldtype: "Divider",
				custom: 1,
				icon: "separator-horizontal",
				desc: __("Horizontal rule"),
			},
			{
				label: __("Image"),
				fieldname: "image",
				fieldtype: "Image",
				custom: 1,
				icon: "image",
				desc: __("Upload an image or use a URL"),
				image_url: "",
				width: "",
			},
			{
				label: __("Barcode"),
				fieldname: "barcode",
				fieldtype: "Barcode",
				custom: 1,
				icon: "barcode",
				desc: __("Barcode or QR code from a field or static value"),
				barcode_field: "",
				barcode_value: "",
				barcode_format: "CODE128",
				show_text: true,
				width: "",
			},
			{
				label: __("Custom Table"),
				fieldname: "repeater",
				fieldtype: "Repeater",
				custom: 1,
				icon: "table",
				desc: __("Child table rows laid out with your own template"),
				source: "",
				repeater_columns: [
					{ template: [], align: "left" },
					{ template: [], align: "right" },
				],
			},
			{
				label: __("Text"),
				fieldname: "static_text",
				fieldtype: "Static Text",
				custom: 1,
				icon: "type",
				desc: __("Fixed text like a title or a note"),
				text: "",
			},
			{
				label: __("Linked Field"),
				fieldname: "linked_field",
				fieldtype: "Linked Field",
				custom: 1,
				icon: "link",
				desc: __("A value from a linked document"),
				link_path: "",
			},
		]);

		function confirm_delete_snippet(name) {
			frappe.confirm(__("Delete the snippet '{0}'?", [name]), () =>
				store.delete_snippet(name)
			);
		}

		// ── helpers ────────────────────────────────────────────────
		function clone_field(df) {
			let cloned = pluck(df, FIELD_PLUCK_KEYS);
			if (cloned.custom) {
				cloned.fieldname += "_" + frappe.utils.get_random(8);
			}
			// Repeater has no title by default — the palette label is only for the palette.
			if (cloned.fieldtype === "Repeater") cloned.label = "";
			return cloned;
		}

		function add_to_layout(df) {
			const lv = layout.value;
			if (!lv) return;
			const sections = (lv.sections ||= []);

			// If a field is selected, insert right after it in the same column.
			// Search body sections and header/footer zones so a selected header field
			// is used as the anchor when inserting from the panel.
			const selected_field = store.selected_field.value;
			const column =
				selected_field && !selected_field.remove && column_of(lv, selected_field);
			if (column) {
				column.fields.splice(
					column.fields.indexOf(selected_field) + 1,
					0,
					clone_field(df)
				);
				return;
			}

			// Otherwise add to the last column of the selected (or last body) section.
			// Header/footer zone sections are valid targets when they are selected.
			const selected = store.selected_section.value;
			const is_valid_target =
				selected &&
				(sections.includes(selected) ||
					selected === lv?.header ||
					selected === lv?.footer);
			let target_section = is_valid_target ? selected : sections.slice(-1)[0];
			if (!target_section) {
				target_section = { label: "", columns: [{ label: "", fields: [] }] };
				sections.push(target_section);
			}
			const last_column = target_section.columns.slice(-1)[0];
			if (!last_column) return;
			last_column.fields.push(clone_field(df));
		}

		function build_field(df) {
			let out = {
				label: df.label,
				fieldname: df.fieldname,
				fieldtype: df.fieldtype,
				options: df.options,
			};
			if (df.fieldtype === "Table") {
				out.table_columns = get_table_columns(df);
			}
			return out;
		}

		function select_section(section) {
			store.scroll_target.value = section;
			store.select_section(section);
		}

		function select_field(field, section, e) {
			const additive = !!(e && (e.metaKey || e.ctrlKey || e.shiftKey));
			if (!additive) store.scroll_target.value = field;
			store.select_field(field, additive);
		}

		const vNodeMenu = {
			mounted(el, { value }) {
				if (!value) return;
				el._pfb_node = value;
				el._pfb_menu = new frappe.ui.ContextMenu({
					target: el,
					options: () => {
						const { field, section } = el._pfb_node;
						return field
							? field_menu_options(store, field, { paste: false })
							: section_menu_options(store, section, { paste: false });
					},
					on_open: () => {
						const { field, section } = el._pfb_node;
						if (field) store.select_field(field);
						else store.select_section(section);
					},
				});
			},
			updated(el, { value }) {
				if (value) el._pfb_node = value;
			},
			unmounted(el) {
				el._pfb_menu?.destroy();
			},
		};

		function select_dropped_layer_field(column, e) {
			const field = column.fields[e.newIndex];
			if (field) store.select_field(field);
		}

		function field_label(f) {
			if (f.label) return f.label;
			if (f.fieldtype === "Repeater") {
				return (
					(f.source && frappe.meta.get_label(meta.value.name, f.source)) ||
					__("Custom Table")
				);
			}
			return known_fieldnames.value.has(f.fieldname) || field_broken(f)
				? f.fieldname
				: __(f.fieldtype || "Field");
		}

		let known_fieldnames = computed(() => {
			const s = new Set((meta.value?.fields || []).map((df) => df.fieldname));
			s.add("name");
			return s;
		});
		function field_broken(f) {
			if (f.custom || f.fieldtype === "Field Template" || !f.fieldname) return false;
			if (is_block(f)) return false;
			return !known_fieldnames.value.has(f.fieldname);
		}

		const FIELD_ICONS = {
			Table: "table",
			"Static Text": "type",
			"Linked Field": "link",
			Repeater: "rows-3",
			Image: "image",
			"Attach Image": "image",
			Attach: "image",
			HTML: "file-text",
			"Text Editor": "file-text",
			"Small Text": "file-text",
			"Long Text": "file-text",
			Text: "file-text",
			Barcode: "barcode",
			Divider: "separator-horizontal",
			Spacer: "minus",
		};
		function field_icon(f) {
			return FIELD_ICONS[f.fieldtype] || "type";
		}

		// the zones are sections too, so the tree lists them alongside the body ones —
		// only their order is fixed, since a header can't become a body section
		let tree_sections = computed({
			get: () => [...zones(layout.value)],
			set: (v) => (layout.value.sections = v.filter((s) => !zone_of(layout.value, s))),
		});

		function letterhead_selected(section) {
			return section === layout.value?.footer
				? store.selected_lh_footer.value
				: store.selected_letterhead.value;
		}
		function select_letterhead(section) {
			store.select_letterhead({ footer: section === layout.value?.footer });
		}

		const zone_label = (section) => zone_label_of(layout.value, section);
		const section_icon = (section) =>
			section.page_break ? "scissors-line-dashed" : "rectangle-horizontal";
		const section_label = (section) =>
			section.label ||
			zone_label(section) ||
			(section.page_break ? __("Page Break") : __("Untitled section"));

		const { is_collapsed, toggle_collapse } = store;

		function clone_as_section() {
			return { label: "", columns: [{ label: "", fields: [] }], page_break: true };
		}

		// Drag-insert bypasses insert_field/insert_section, so freshen here too — a custom
		// field dropped twice would otherwise carry the same fieldname into both copies.
		function clone_snippet(snip) {
			const clone = clone_plain(snip.content);
			if (snip.snippet_type === "Field") return freshen_field(clone);
			delete clone.remove;
			(clone.columns || []).forEach((c) => (c.fields || []).forEach(freshen_field));
			return clone;
		}

		const SNIPPET_GROUPS = [
			{
				type: "Section",
				drag_group: "sections",
				icon: "layout-template",
				desc: __("Section"),
			},
			{ type: "Field", drag_group: "fields", icon: "text-cursor-input", desc: __("Field") },
		];

		let snippet_groups = computed(() =>
			SNIPPET_GROUPS.map((grp) => ({
				...grp,
				items: store.snippets.value.filter((s) => s.snippet_type === grp.type),
			}))
		);

		function new_section() {
			return { label: "", columns: [{ label: "", fields: [] }] };
		}

		function clone_section_block(block) {
			return block.fieldname === "page_break" ? clone_as_section() : new_section();
		}

		function add_section_block(block) {
			if (!layout.value) return;
			store.insert_section(
				block.fieldname === "page_break" ? clone_as_section() : new_section()
			);
		}

		// ── computed: field groups (by section break labels) ────────
		let field_groups = computed(() => {
			const q = search_text.value.toLowerCase();

			// the document's own fields sit under its name, the way a section break names its own
			const groups = [{ label: meta.value.name, fields: [] }];
			let current = groups[0];

			// Always show ID field first
			const id_field = build_field({
				label: __("ID (name)"),
				fieldname: "name",
				fieldtype: "Data",
			});
			if (!q || "id name".includes(q)) {
				current.fields.push(id_field);
			}

			for (const df of meta.value.fields) {
				if (df.fieldtype === "Section Break") {
					if (df.label) {
						current = { label: df.label, fields: [] };
						groups.push(current);
					}
					continue;
				}
				if (df.fieldtype === "Column Break") continue;
				if (!is_printable_docfield(df)) continue;

				if (q) {
					const match =
						(df.fieldname || "").toLowerCase().includes(q) ||
						(df.label || "").toLowerCase().includes(q);
					if (!match) continue;
				}

				current.fields.push(build_field(df));
			}

			return groups.filter((g) => g.fields.length);
		});

		// the indicator is the moving bar under the active tab; espresso's tabs.css
		// reads its offset and width from these two custom properties
		let tablist = ref(null);
		let indicator_style = ref({});
		function move_indicator() {
			const tab = tablist.value?.querySelector('[data-state="active"]');
			if (!tab) return;
			indicator_style.value = {
				"--es-tabs-indicator-x": `${tab.offsetLeft}px`,
				"--es-tabs-indicator-w": `${tab.offsetWidth}px`,
			};
		}

		watch(activeTab, (tab) => {
			localStorage.setItem(TAB_STORE_KEY, tab);
			nextTick(move_indicator);
		});

		// ── computed: misc ─────────────────────────────────────────
		// ── lifecycle ──────────────────────────────────────────────
		onMounted(() => {
			document.addEventListener("keydown", handle_slash_key);
			nextTick(move_indicator);
		});

		onUnmounted(() => {
			document.removeEventListener("keydown", handle_slash_key);
		});

		function handle_slash_key(e) {
			if (
				e.key === "/" &&
				!e.ctrlKey &&
				!e.metaKey &&
				document.activeElement.tagName !== "INPUT" &&
				document.activeElement.tagName !== "TEXTAREA"
			) {
				e.preventDefault();
				focus_search();
			}
		}
		const drag_events = {
			...DRAG_OPTIONS,
			onStart: () => setDragging(true),
			onEnd: () => setDragging(false),
		};
		function clone_list(list, name, clone, item, extra = {}) {
			return h(
				draggable,
				{
					list,
					group: { name, pull: "clone", put: false },
					sort: false,
					clone,
					itemKey: "fieldname",
					...extra,
					...drag_events,
				},
				{ item: ({ element }) => item(element) }
			);
		}
		function fields_tab() {
			const groups = field_groups.value;
			return h("div", { class: "pfb-tab-body pfb-fields-tab" }, [
				h("div", { class: "pfb-search-wrap" }, [
					h("span", {
						class: "pfb-search-icon",
						innerHTML: frappe.utils.icon("search", "sm"),
					}),
					withDirectives(
						h("input", {
							ref: search_input,
							class: "pfb-search",
							type: "text",
							placeholder: __("Search fields"),
							"onUpdate:modelValue": (v) => (search_text.value = v),
						}),
						[[vModelText, search_text.value]]
					),
					h("kbd", { class: "pfb-search-kbd", onClick: focus_search }, "/"),
				]),
				...groups.map((group, key) =>
					h("div", { class: "pfb-field-group", key }, [
						group.label && h("div", { class: "pfb-group-label" }, group.label),
						clone_list(group.fields, "fields", clone_field, (element) =>
							h(
								"div",
								{
									class: "pfb-field-row",
									title: element.fieldname,
									onClick: () => add_to_layout(element),
								},
								[
									h("span", { class: "pfb-field-label" }, element.label),
									h("span", { class: "pfb-field-type" }, element.fieldtype),
								]
							)
						),
					])
				),
				!groups.length &&
					h(EmptyState, {
						icon: "search",
						title: search_text.value
							? __("No fields match")
							: __("No printable fields"),
						description: search_text.value
							? __("Try a different word.")
							: __("This document type has no fields to print."),
					}),
			]);
		}
		function blocks_tab() {
			const card = (element, add) =>
				h(BlockCard, {
					icon: element.icon,
					name: element.label,
					desc: element.desc,
					title: element.desc,
					onClick: () => add(element),
				});
			return h("div", { class: "pfb-tab-body pfb-blocks-tab" }, [
				clone_list(draggable_blocks.value, "fields", clone_field, (element) =>
					card(element, add_to_layout)
				),
				clone_list(
					section_blocks,
					"sections",
					clone_section_block,
					(element) => card(element, add_section_block),
					{ class: "mt-2" }
				),
			]);
		}
		function library_tab() {
			return h("div", { class: "pfb-tab-body" }, [
				h("div", { class: "pfb-group-label" }, __("Saved Snippets")),
				...snippet_groups.value
					.filter((group) => group.items.length)
					.map((group) =>
						clone_list(
							group.items,
							group.drag_group,
							clone_snippet,
							(snip) =>
								h(
									BlockCard,
									{
										icon: group.icon,
										name: snip.name,
										desc: group.desc,
										title: __("Drag into the layout, or click to insert"),
										onClick: () => store.insert_snippet(snip.name),
									},
									{
										action: () =>
											h("button", {
												class: "es-button",
												"data-size": "xs",
												"data-variant": "ghost",
												"data-theme": "red",
												"data-icon-button": "true",
												title: __("Delete snippet"),
												onClick(e) {
													e.stopPropagation();
													confirm_delete_snippet(snip.name);
												},
												innerHTML: frappe.utils.icon("trash", "sm"),
											}),
									}
								),
							{
								key: group.type,
								itemKey: "name",
								filter: "button",
								preventOnFilter: false,
							}
						)
					),
			]);
		}
		function tree_row(
			select,
			icon,
			label,
			{ node, active, classes, attrs, extra, muted } = {}
		) {
			return h(
				"div",
				{
					class: ["pfb-tree-row", classes, { active }],
					role: "treeitem",
					tabindex: "0",
					"aria-selected": active,
					...attrs,
					onClick: select,
					onKeydown(e) {
						if (e.key === "Enter" || e.key === " ") {
							e.preventDefault();
							select(e);
						}
					},
				},
				[
					node
						? h("button", {
								class: ["pfb-tree-chevron", { collapsed: is_collapsed(node) }],
								onClick(e) {
									e.stopPropagation();
									toggle_collapse(node);
								},
								innerHTML: frappe.utils.icon("chevron-down", "sm"),
						  })
						: h("span", { class: "pfb-tree-spacer" }),
					h("span", {
						class: "pfb-tree-icon",
						innerHTML: frappe.utils.icon(icon, "sm"),
					}),
					h("span", { class: ["pfb-tree-label", { "text-muted": muted }] }, label),
					...(extra || []),
				]
			);
		}
		function layer_field(field, section) {
			return withDirectives(
				tree_row(
					(e) => select_field(field, section, e),
					field_icon(field),
					field_label(field),
					{
						active: store.selected_fields.value.includes(field),
						classes: {
							"pfb-tree-hover": store.hovered_node.value === field,
							"pfb-tree-row--conditional": !!field.visible_if,
						},
						attrs: {
							onMouseenter: () => (store.hovered_field.value = field),
							onMouseleave: () => (store.hovered_field.value = null),
						},
						extra: [
							field.visible_if &&
								h("span", {
									class: "pfb-tree-eye",
									title: __("Shown only when: {0}", [field.visible_if]),
									innerHTML: frappe.utils.icon("eye", "sm"),
								}),
							field_broken(field) &&
								h("span", {
									class: "pfb-tree-warn",
									title: __("Field “{0}” no longer exists on {1}", [
										field.fieldname,
										meta.value.name,
									]),
									innerHTML: frappe.utils.icon("triangle-alert", "sm"),
								}),
						],
					}
				),
				[
					[vShow, !field.remove],
					[vNodeMenu, { field }],
				]
			);
		}
		function layer_column(section, col, ci) {
			const single = section.columns.length === 1;
			return h("div", { class: "pfb-tree-node", key: ci }, [
				!single &&
					tree_row(
						() => select_section(section),
						"columns-2",
						__("Column {0}", [ci + 1]),
						{ node: col.fields.length ? col : null, muted: true }
					),
				(single || !is_collapsed(col)) &&
					h(
						draggable,
						{
							modelValue: col.fields,
							"onUpdate:modelValue": (items) => (col.fields = items),
							class: [
								"pfb-tree-children pfb-tree-fields",
								{ "pfb-tree-fields--flush": single },
							],
							group: "pfb-tree-fields",
							itemKey: "id",
							emptyInsertThreshold: 20,
							...drag_events,
							onAdd: (e) => select_dropped_layer_field(col, e),
						},
						{ item: ({ element }) => layer_field(element, section) }
					),
			]);
		}
		function layer_section({ element: section }) {
			const zone = zone_label(section);
			return h("div", { class: "pfb-tree-node" }, [
				withDirectives(
					tree_row(
						() => select_section(section),
						section_icon(section),
						section_label(section),
						{
							node: section,
							active: store.selected_sections.value.includes(section),
							classes: {
								"pfb-drag-handle": !zone,
								"pfb-tree-hover": store.hovered_node.value === section,
							},
							attrs: {
								"aria-expanded": !is_collapsed(section),
								onMouseenter: () => (store.hovered_section.value = section),
								onMouseleave: () => (store.hovered_section.value = null),
							},
						}
					),
					[[vNodeMenu, zone ? null : { section }]]
				),
				!is_collapsed(section) &&
					h("div", { class: "pfb-tree-children" }, [
						zone &&
							letterhead.value &&
							tree_row(
								() => select_letterhead(section),
								"image",
								letterhead.value.name,
								{ active: letterhead_selected(section) }
							),
						...section.columns.map((col, i) => layer_column(section, col, i)),
					]),
			]);
		}
		function layers_tab() {
			return h("div", { class: "pfb-tab-body pfb-tree", role: "tree" }, [
				layout.value &&
					h(
						draggable,
						{
							modelValue: tree_sections.value,
							"onUpdate:modelValue": (items) => (tree_sections.value = items),
							group: "pfb-tree-sections",
							handle: ".pfb-drag-handle",
							itemKey: "id",
							move: (e) => !!e.related?.querySelector(".pfb-drag-handle"),
							...drag_events,
						},
						{ item: layer_section }
					),
				!layout.value?.sections.length &&
					h(EmptyState, {
						icon: "rows-3",
						title: __("No sections yet"),
						description: __("Add a section to the canvas to see it here."),
					}),
			]);
		}
		const panels = {
			fields: fields_tab,
			blocks: blocks_tab,
			library: library_tab,
			layers: layers_tab,
		};
		return () =>
			h("div", { class: "pfb-sidebar" }, [
				h("div", { class: "es-tabs", "data-orientation": "horizontal" }, [
					h("div", { class: "es-tabs__list", role: "tablist", ref: tablist }, [
						...tabs.value.map((tab) =>
							h(
								"button",
								{
									key: tab.id,
									class: "es-tabs__tab",
									"data-tab": tab.id,
									"data-state":
										activeTab.value === tab.id ? "active" : "inactive",
									role: "tab",
									"aria-selected": activeTab.value === tab.id,
									onClick: () => (activeTab.value = tab.id),
								},
								tab.label
							)
						),
						h("span", { class: "es-tabs__indicator", style: indicator_style.value }),
					]),
				]),
				panels[activeTab.value]?.(),
			]);
	},
};
