<template>
	<div class="pfb-sidebar">
		<!-- Tab bar: the Espresso tabs contract (es-tabs), same markup the desk's
		     frappe.ui.Tabs and frappe-ui's Tabs.vue render -->
		<div class="es-tabs" data-orientation="horizontal">
			<div class="es-tabs__list" role="tablist" ref="tablist">
				<button
					v-for="tab in tabs"
					:key="tab.id"
					class="es-tabs__tab"
					:data-tab="tab.id"
					:data-state="activeTab === tab.id ? 'active' : 'inactive'"
					role="tab"
					:aria-selected="activeTab === tab.id"
					@click="activeTab = tab.id"
				>
					{{ tab.label }}
				</button>
				<span class="es-tabs__indicator" :style="indicator_style"></span>
			</div>
		</div>

		<!-- ── Fields ────────────────────────────────────────── -->
		<div v-if="activeTab === 'fields'" class="pfb-tab-body pfb-fields-tab">
			<!-- Search -->
			<div class="pfb-search-wrap">
				<span class="pfb-search-icon" v-html="frappe.utils.icon('search', 'sm')"></span>
				<input
					ref="search_input"
					class="pfb-search"
					type="text"
					:placeholder="__('Search fields')"
					v-model="search_text"
				/>
				<kbd class="pfb-search-kbd" @click="focus_search">/</kbd>
			</div>

			<!-- Groups -->
			<div v-for="(group, gi) in field_groups" :key="gi" class="pfb-field-group">
				<div v-if="group.label" class="pfb-group-label">{{ group.label }}</div>
				<draggable
					:list="group.fields"
					:group="{ name: 'fields', pull: 'clone', put: false }"
					:sort="false"
					:clone="clone_field"
					item-key="fieldname"
					v-bind="DRAG_OPTIONS"
					@start="setDragging(true)"
					@end="setDragging(false)"
				>
					<template #item="{ element }">
						<div
							class="pfb-field-row"
							:title="element.fieldname"
							role="button"
							tabindex="0"
							@keydown.enter.self.prevent="$event.currentTarget.click()"
							@keydown.space.self.prevent="$event.currentTarget.click()"
							@click="add_to_layout(element)"
						>
							<span
								class="pfb-field-label"
								:class="{ 'pfb-field-label--match': element.matched_column }"
								>{{
									element.matched_column
										? `${element.label} › ${element.matched_column}`
										: element.label
								}}</span
							>
							<span class="pfb-field-type">{{ element.fieldtype }}</span>
						</div>
					</template>
				</draggable>
			</div>

			<EmptyState
				v-if="!field_groups.length"
				icon="search"
				:title="search_text ? __('No fields match') : __('No printable fields')"
				:description="
					search_text
						? __('Try a different word.')
						: __('This document type has no fields to print.')
				"
			/>
		</div>

		<!-- ── Blocks ─────────────────────────────────────────── -->
		<div v-else-if="activeTab === 'blocks'" class="pfb-tab-body pfb-blocks-tab">
			<draggable
				:list="draggable_blocks"
				:group="{ name: 'fields', pull: 'clone', put: false }"
				:sort="false"
				:clone="clone_field"
				item-key="fieldname"
				v-bind="DRAG_OPTIONS"
				@start="setDragging(true)"
				@end="setDragging(false)"
			>
				<template #item="{ element }">
					<BlockCard
						:icon="element.icon"
						:name="element.label"
						:desc="element.desc"
						:title="element.desc"
						@click="add_to_layout(element)"
					/>
				</template>
			</draggable>

			<draggable
				class="mt-2"
				:list="section_blocks"
				:group="{ name: 'sections', pull: 'clone', put: false }"
				:sort="false"
				:clone="clone_section_block"
				item-key="fieldname"
				v-bind="DRAG_OPTIONS"
				@start="setDragging(true)"
				@end="setDragging(false)"
			>
				<template #item="{ element }">
					<BlockCard
						:icon="element.icon"
						:name="element.label"
						:desc="element.desc"
						:title="element.desc"
						@click="add_section_block(element)"
					/>
				</template>
			</draggable>
		</div>

		<!-- ── Library ───────────────────────────────────────── -->
		<div v-else-if="activeTab === 'library'" class="pfb-tab-body">
			<div class="pfb-group-label">
				{{ __("Saved Snippets") }}
			</div>
			<template v-for="grp in snippet_groups" :key="grp.type">
				<draggable
					v-if="grp.items.length"
					:list="grp.items"
					:group="{ name: grp.drag_group, pull: 'clone', put: false }"
					:sort="false"
					:clone="clone_snippet"
					item-key="name"
					filter="button"
					:preventOnFilter="false"
					v-bind="DRAG_OPTIONS"
					@start="setDragging(true)"
					@end="setDragging(false)"
				>
					<template #item="{ element: snip }">
						<BlockCard
							:icon="grp.icon"
							:name="snip.name"
							:desc="grp.desc"
							:title="__('Drag into the layout, or click to insert')"
							@click="add_snippet(snip)"
						>
							<template #action>
								<button
									class="es-button"
									data-size="xs"
									data-variant="ghost"
									data-theme="red"
									data-icon-button="true"
									:title="__('Delete snippet')"
									@click.stop="confirm_delete_snippet(snip.name)"
									v-html="frappe.utils.icon('trash', 'sm')"
								></button>
							</template>
						</BlockCard>
					</template>
				</draggable>
			</template>
		</div>

		<!-- ── Layers ─────────────────────────────────────────── -->
		<div v-else-if="activeTab === 'layers'" class="pfb-tab-body pfb-tree" role="tree">
			<EmptyState
				v-if="!layout"
				icon="rows-3"
				:title="__('No sections yet')"
				:description="__('Add a section to the canvas to see it here.')"
			/>
			<draggable
				v-else
				v-model="tree_sections"
				group="pfb-tree-sections"
				handle=".pfb-drag-handle"
				item-key="id"
				:move="(e) => !!e.related?.querySelector('.pfb-drag-handle')"
				v-bind="DRAG_OPTIONS"
				@start="setDragging(true)"
				@end="setDragging(false)"
			>
				<template #item="{ element: section }">
					<div class="pfb-tree-node">
						<div
							v-node-menu="zone_label(section) ? null : { section }"
							class="pfb-tree-row"
							@mouseenter="store.hovered_section.value = section"
							@mouseleave="store.hovered_section.value = null"
							:class="{
								'pfb-drag-handle': !zone_label(section),
								active: store.selected_sections.value.includes(section),
								'pfb-tree-hover': store.hovered_node.value === section,
							}"
							role="treeitem"
							tabindex="0"
							:aria-expanded="!is_collapsed(section)"
							:aria-selected="store.selected_sections.value.includes(section)"
							@click="select_section(section, $event)"
							@keydown.enter.self.prevent="select_section(section, $event)"
							@keydown.space.self.prevent="select_section(section, $event)"
						>
							<button
								class="pfb-tree-chevron"
								:class="{ collapsed: is_collapsed(section) }"
								@click.stop="toggle_collapse(section)"
								v-html="frappe.utils.icon('chevron-down', 'sm')"
							></button>
							<span
								class="pfb-tree-icon"
								v-html="frappe.utils.icon(section_icon(section), 'sm')"
							></span>
							<span class="pfb-tree-label">{{ section_label(section) }}</span>
						</div>
						<div v-if="!is_collapsed(section)" class="pfb-tree-children">
							<div
								v-if="zone_label(section) && letterhead"
								class="pfb-tree-row"
								:class="{ active: letterhead_selected(section) }"
								role="treeitem"
								tabindex="0"
								:aria-selected="letterhead_selected(section)"
								@click="select_letterhead(section)"
								@keydown.enter.self.prevent="select_letterhead(section)"
								@keydown.space.self.prevent="select_letterhead(section)"
							>
								<span class="pfb-tree-spacer"></span>
								<span
									class="pfb-tree-icon"
									v-html="frappe.utils.icon('image', 'sm')"
								></span>
								<span class="pfb-tree-label">{{ letterhead.name }}</span>
							</div>
							<div
								v-for="(col, ci) in section.columns"
								:key="ci"
								class="pfb-tree-node"
							>
								<!-- a lone column isn't a real division of the section, so it
								     only earns a row once there's more than one -->
								<div
									v-if="section.columns.length > 1"
									class="pfb-tree-row"
									role="treeitem"
									tabindex="0"
									@click="select_section(section)"
									@keydown.enter.self.prevent="select_section(section)"
									@keydown.space.self.prevent="select_section(section)"
								>
									<button
										v-if="col.fields.length"
										class="pfb-tree-chevron"
										:class="{ collapsed: is_collapsed(col) }"
										@click.stop="toggle_collapse(col)"
										v-html="frappe.utils.icon('chevron-down', 'sm')"
									></button>
									<span v-else class="pfb-tree-spacer"></span>
									<span
										class="pfb-tree-icon"
										v-html="frappe.utils.icon('columns-2', 'sm')"
									></span>
									<span class="pfb-tree-label text-muted">
										{{ __("Column {0}", [ci + 1]) }}
									</span>
								</div>
								<draggable
									v-if="section.columns.length === 1 || !is_collapsed(col)"
									v-model="col.fields"
									class="pfb-tree-children pfb-tree-fields"
									:class="{
										'pfb-tree-fields--flush': section.columns.length === 1,
									}"
									group="pfb-tree-fields"
									item-key="id"
									:emptyInsertThreshold="20"
									v-bind="DRAG_OPTIONS"
									@start="setDragging(true)"
									@end="setDragging(false)"
									@add="(e) => select_dropped_layer_field(col, e)"
								>
									<template #item="{ element: field }">
										<div
											v-show="!field.remove"
											v-node-menu="{ field }"
											class="pfb-tree-row"
											:class="{
												active: store.selected_fields.value.includes(
													field
												),
												'pfb-tree-hover':
													store.hovered_node.value === field,
												'pfb-tree-row--conditional': !!field.visible_if,
											}"
											@mouseenter="store.hovered_field.value = field"
											@mouseleave="store.hovered_field.value = null"
											role="treeitem"
											tabindex="0"
											:aria-selected="
												store.selected_fields.value.includes(field)
											"
											@click="select_field(field, section, $event)"
											@keydown.enter.self.prevent="
												select_field(field, section, $event)
											"
											@keydown.space.self.prevent="
												select_field(field, section, $event)
											"
										>
											<span class="pfb-tree-spacer"></span>
											<span
												class="pfb-tree-icon"
												v-html="frappe.utils.icon(field_icon(field), 'sm')"
											></span>
											<span class="pfb-tree-label">{{
												field_label(field)
											}}</span>
											<span
												v-if="field.visible_if"
												class="pfb-tree-eye"
												:title="
													__('Shown only when: {0}', [field.visible_if])
												"
												v-html="frappe.utils.icon('eye', 'sm')"
											></span>
											<span
												v-if="field_broken(field)"
												class="pfb-tree-warn"
												:title="
													__(
														'Field \u201c{0}\u201d no longer exists on {1}',
														[field.fieldname, meta.name]
													)
												"
												v-html="frappe.utils.icon('triangle-alert', 'sm')"
											></span>
										</div>
									</template>
								</draggable>
							</div>
						</div>
					</div>
				</template>
			</draggable>
			<EmptyState
				v-if="layout && !layout.sections.length"
				icon="rows-3"
				:title="__('No sections yet')"
				:description="__('Add a section to the canvas to see it here.')"
			/>
		</div>
	</div>
</template>

<script setup>
import draggable from "vuedraggable";
import { is_block, is_printable_docfield } from "../fieldtypes";
import {
	DRAG_OPTIONS,
	clone_plain,
	freshen_field,
	get_table_columns,
	pluck,
	setDragging,
	FIELD_PLUCK_KEYS,
} from "../utils";
import BlockCard from "./BlockCard.vue";
import EmptyState from "./EmptyState.vue";
import {
	column_of,
	fields,
	section_of,
	zone_label as zone_label_of,
	zone_of,
	zones,
} from "../layout";
import { field_menu_options, section_menu_options } from "../composables/useNodeMenu";
import { computed, onMounted, onUnmounted, nextTick, ref, watch, inject } from "vue";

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
	frappe.confirm(__("Delete the snippet '{0}'?", [name]), () => store.delete_snippet(name));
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
	const column = selected_field && !selected_field.remove && column_of(lv, selected_field);
	if (column) {
		const index = column.fields.indexOf(selected_field) + 1;
		column.fields.splice(index, 0, clone_field(df));
		select_field(column.fields[index]);
		return;
	}

	// Otherwise add to the last column of the selected (or last body) section.
	// Header/footer zone sections are valid targets when they are selected.
	const selected = store.selected_section.value;
	const is_valid_target =
		selected &&
		(sections.includes(selected) || selected === lv?.header || selected === lv?.footer);
	let target_section = is_valid_target ? selected : sections.slice(-1)[0];
	if (!target_section) {
		target_section = { label: "", columns: [{ label: "", fields: [] }] };
		sections.push(target_section);
	}
	const last_column = target_section.columns.slice(-1)[0];
	if (!last_column) return;
	last_column.fields.push(clone_field(df));
	select_field(last_column.fields.at(-1));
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

const is_additive = (e) => !!(e && (e.metaKey || e.ctrlKey || e.shiftKey));

function select_section(section, e) {
	const additive = !zone_label(section) && is_additive(e);
	if (!additive) store.scroll_target.value = section;
	store.select_section(section, additive);
}

function select_field(field, section, e) {
	const additive = is_additive(e);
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
				if (field) {
					if (!store.selected_fields.value.includes(field)) store.select_field(field);
				} else if (!store.selected_sections.value.includes(section)) {
					store.select_section(section);
				}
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
			(f.source && frappe.meta.get_label(meta.value.name, f.source)) || __("Custom Table")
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
	(section.page_break && fields(section).next().done
		? __("Page Break")
		: __("Untitled section"));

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
	{ type: "Section", drag_group: "sections", icon: "layout-template", desc: __("Section") },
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
	if (block.fieldname === "page_break") {
		const { sections } = layout.value;
		const selected =
			store.selected_section.value || section_of(layout.value, store.selected_field.value);
		return store.set_page_break(sections.includes(selected) ? selected : sections.at(-1));
	}
	store.insert_section(new_section());
	select_section(store.selected_section.value);
}

function add_snippet(snip) {
	store.insert_snippet(snip.name);
	store.scroll_target.value = store.selected_field.value || store.selected_section.value;
}

// ── computed: field groups (by section break labels) ────────
let field_groups = computed(() => {
	const q = search_text.value.trim().toLowerCase();
	const matches = (df) =>
		(df.fieldname || "").toLowerCase().includes(q) ||
		(df.label || "").toLowerCase().includes(q);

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

		const field = build_field(df);
		if (!matches(df)) {
			if (df.fieldtype !== "Table") continue;
			const columns = (frappe.get_meta(df.options)?.fields || []).filter(
				(col) => is_printable_docfield(col) && matches(col)
			);
			const column = columns.find((col) => col.label?.toLowerCase() === q) || columns[0];
			if (!column) continue;
			field.matched_column = column.label || column.fieldname;
			if (!field.table_columns.some((col) => col.fieldname === column.fieldname)) {
				field.table_columns.push({
					...pluck(column, ["label", "fieldname", "fieldtype", "options"]),
					width: 10,
				});
			}
		}

		current.fields.push(field);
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
</script>

<style scoped>
/* ── Sidebar shell ───────────────────────────────────────── */
.pfb-sidebar {
	width: 260px;
	flex-shrink: 0;
	height: 100%;
	display: flex;
	flex-direction: column;
	border-inline-end: 1px solid var(--border-color);
	background: var(--fg-color);
}

/* the tab bar itself is styled by espresso/components/tabs.css; the sidebar is
   narrower than a page, so it takes a tighter rhythm than the default */
.es-tabs {
	flex-shrink: 0;
}

.es-tabs__list {
	height: 44px;
	box-sizing: border-box;
	align-items: center;
	/* the four tabs spread across the panel rather than bunching at the left;
	   the gap is a floor, so a narrower sidebar closes it up instead of overflowing */
	justify-content: space-between;
	gap: calc(var(--spacing) * 2);
	padding-block: 0;
	padding-inline: calc(var(--spacing) * 4);
}

.es-tabs__tab {
	padding-block: calc(var(--spacing) * 2);
	font-size: var(--text-sm);
}

/* ── Tab body ─────────────────────────────────────────────── */
.pfb-tab-body {
	flex: 1;
	overflow-y: auto;
	/* each tab sets its own first-item spacing so all four start 16px under the
	   tab bar, on the same 16px left grid */
	padding: 0;
}

.pfb-blocks-tab {
	padding-top: 8px;
}

/* ── Search (Fields tab) ─────────────────────────────────── */
.pfb-search-wrap {
	display: flex;
	align-items: center;
	gap: 6px;
	height: 28px;
	margin: 16px 16px 0;
	padding: 0 8px;
	border-radius: var(--radius);
	background: var(--surface-gray-2);
}

.pfb-search-wrap:focus-within {
	box-shadow: var(--focus-default);
}

/* the field is a plain fill, so the shortcut badge sits on the panel colour to stay legible */
.pfb-search-kbd {
	flex-shrink: 0;
	font-family: inherit;
	font-size: var(--text-tiny);
	color: var(--ink-gray-6);
	/* a hint, not a control: an outline on the field's own fill, never a white chip */
	background: transparent;
	border: 1px solid var(--outline-gray-2);
	border-radius: 3px;
	padding: 0 5px;
	cursor: pointer;
	line-height: 1.5;
}

.pfb-search-icon {
	display: flex;
	flex-shrink: 0;
	/* frappe icons paint with --icon-stroke, which the desk sets to gray-700;
	   `color` alone leaves the glyph almost black next to the placeholder */
	--icon-stroke: var(--ink-gray-5);
	color: var(--ink-gray-5);
}

.pfb-search {
	flex: 1;
	border: none;
	background: transparent;
	font-size: var(--text-sm);
	color: var(--text-color);
	outline: none;
	padding: 0;
	min-width: 0;
}

.pfb-search::placeholder {
	color: var(--ink-gray-6);
}

/* ── Group label ─────────────────────────────────────────── */
.pfb-group-label {
	font-size: var(--text-base);
	font-weight: var(--weight-semibold);
	letter-spacing: 0;
	color: var(--text-color);
	padding: 16px 16px 6px;
	display: flex;
	justify-content: space-between;
	align-items: center;
}

/* ── Field row (Fields tab) ──────────────────────────────── */
.pfb-field-row {
	display: flex;
	align-items: center;
	gap: 8px;
	min-height: 39px;
	/* hover is a pill inset from the panel edge, so the row carries 8px of margin
	   and 8px of padding and the label still sits on the 16px text grid */
	margin: 0 8px;
	padding: 4px 8px;
	border-radius: var(--radius);
	font-size: var(--text-sm);
	cursor: grab;
}

.pfb-field-row:hover {
	background: var(--surface-gray-1);
}

.pfb-field-label {
	flex: 1;
	min-width: 0;
	overflow: hidden;
	text-overflow: ellipsis;
	white-space: nowrap;
	font-weight: var(--weight-regular);
}

.pfb-field-label--match {
	white-space: normal;
}

.pfb-field-type {
	font-size: var(--text-tiny);
	color: var(--ink-gray-6);
	padding: 2px 0;
	white-space: nowrap;
	flex-shrink: 0;
}

/* ── Outline tab (tree) ──────────────────────────────────── */
.pfb-tree {
	padding: 12px 8px 0;
}

.pfb-tree-row {
	display: flex;
	align-items: center;
	gap: 6px;
	/* the website builder sizes a layer row by its content, not a fixed height */
	padding: 4px 8px;
	border-radius: var(--radius);
	cursor: pointer;
	font-size: var(--text-base);
	user-select: none;
}

/* hovering a section or a column rings its whole subtree, the way the website
   builder's layers do; a field has no subtree, so it rings its own row */
.pfb-tree-row.pfb-tree-hover,
.pfb-tree-row.active,
.pfb-tree-node:has(> .pfb-tree-row:hover),
.pfb-tree-children > .pfb-tree-row:hover {
	outline: 1px solid var(--pfb-accent);
	outline-offset: -1px;
	border-radius: var(--radius);
}

/* inside the subtree ring, the section row's own ring reads as a rule under its label */
.pfb-tree-node:has(> .pfb-tree-row:hover) > .pfb-tree-row.pfb-tree-hover {
	outline: none;
}

.pfb-tree-row.active:focus-visible {
	outline: 2px solid var(--ink-gray-5);
	outline-offset: -2px;
}

.pfb-tree-row.active {
	font-weight: 500;
}

.pfb-tree-row.active .pfb-tree-label {
	color: var(--ink-gray-9);
}

.pfb-tree-row--conditional .pfb-tree-label {
	color: var(--ink-gray-6);
}

.pfb-tree-chevron {
	display: flex;
	align-items: center;
	justify-content: center;
	width: 16px;
	height: 16px;
	padding: 0;
	border: none;
	background: transparent;
	cursor: pointer;
	color: var(--ink-gray-5);
	flex-shrink: 0;
	transition: transform 0.12s ease;
}

.pfb-tree-chevron.collapsed {
	transform: rotate(-90deg);
}

.pfb-tree-spacer {
	width: 16px;
	flex-shrink: 0;
}

.pfb-tree-icon {
	display: flex;
	align-items: center;
	color: var(--ink-gray-5);
	flex-shrink: 0;
}

.pfb-tree-row.active .pfb-tree-icon {
	color: var(--ink-gray-6);
}

.pfb-tree-label {
	flex: 1;
	overflow: hidden;
	text-overflow: ellipsis;
	white-space: nowrap;
}

.pfb-tree-warn,
.pfb-tree-eye {
	display: inline-flex;
	flex-shrink: 0;
}

.pfb-tree-warn {
	color: var(--text-on-orange, #b95000);
}

.pfb-tree-eye {
	--icon-stroke: var(--ink-gray-5);
}

/* a level of nesting is padding inside the row, so the row still spans the panel */
.pfb-tree-children > .pfb-tree-row,
.pfb-tree-children > .pfb-tree-node > .pfb-tree-row {
	padding-inline-start: calc(var(--spacing) * 8);
}

.pfb-tree-children .pfb-tree-children > .pfb-tree-row {
	padding-inline-start: calc(var(--spacing) * 14);
}

/* an empty column is a drop target only while a drag is running */
body.pfb-dragging .pfb-tree-fields {
	min-height: 8px;
}

/* single-column sections have no Column row, so their fields sit directly
   under the section instead of indenting past a row that isn't there */
.pfb-tree-children .pfb-tree-children.pfb-tree-fields--flush > .pfb-tree-row {
	padding-inline-start: calc(var(--spacing) * 8);
}

.pfb-field-group {
	padding-bottom: 4px;
	border-bottom: 1px solid var(--border-color);
}

.pfb-field-group:last-child {
	border-bottom: none;
}
</style>
