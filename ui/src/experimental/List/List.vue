<!--
  The list table on frappe-ui's list molecule: a sticky header with sort and drag-resize, a
  checkbox column with select-all, and rows that are links. It fetches and stores nothing.
-->
<template>
	<ScrollArea
		ref="scroller"
		orientation="both"
		viewportClass="overscroll-y-none"
		class="min-h-0 flex-1"
	>
		<FrappeList
			:divider="editable ? 'full' : 'inset'"
			:columns="tracks"
			:rowHeight="rowHeight"
			:style="{
				'--list-row-padding-x': ROW_PADDING_X,
				'--list-gap': editable ? SHEET_GAP : undefined,
				paddingInline,
			}"
			class="flex w-max min-w-full flex-col"
			:class="{ 'list-sheet': editable }"
			v-bind="editable ? { role: 'grid' } : {}"
		>
			<ListHeader class="group sticky top-0 z-10 bg-surface-base">
				<div class="flex items-center ps-[calc(0.5rem+1px)]" role="columnheader">
					<Checkbox
						:modelValue="selectAllState === 'all'"
						:indeterminate="selectAllState === 'some'"
						aria-label="Select all"
						@update:modelValue="toggleSelectAll"
					/>
				</div>
				<div
					v-for="column in columns"
					:key="column.fieldname"
					class="relative flex min-w-0"
					:class="[alignClass(column), { 'list-column-line items-center': editable }]"
				>
					<ListHeaderCellSort
						v-if="sortable && column.sortable !== false"
						class="min-w-0"
						:direction="directionFor(sort, column.fieldname)"
						:align="column.align === 'right' ? 'end' : 'start'"
						@click="sort = nextSort(sort, column.fieldname)"
					>
						<slot name="header-cell" :column="column">{{ column.label }}</slot>
					</ListHeaderCellSort>
					<ListHeaderCell v-else class="min-w-0">
						<slot name="header-cell" :column="column">{{ column.label }}</slot>
					</ListHeaderCell>
					<!-- The handle sits in the column gap, so a right-aligned label stays clear of it. -->
					<span
						v-if="column.resizable !== false"
						class="absolute inset-y-0 -right-2 flex w-2 cursor-col-resize items-center justify-center"
						@pointerdown.stop.prevent="startResize(column, $event)"
						@dblclick.stop.prevent="resetColumn(column)"
					>
						<span
							class="h-4 border-l border-outline-gray-2 opacity-0 transition-opacity group-hover:opacity-100"
							:class="{ 'opacity-100': resizingFieldname === column.fieldname }"
						/>
					</span>
				</div>
			</ListHeader>

			<div
				v-if="rows.length"
				ref="body"
				v-bind="{ ...wrapperProps, ...bodyAttrs }"
				role="presentation"
				v-on="editable ? editingListeners : {}"
			>
				<ListRow
					v-for="{ row, shown } in renderedRows"
					:key="rowValue(row)"
					:value="rowValue(row)"
					:route="rowLink?.(row)"
				>
					<!-- The molecule's own `selectable` turns a row click into a toggle; the row must stay
						a link, so the checkbox is drawn here (frappe/frappe-ui#1131). -->
					<ListCell class="ps-[calc(0.5rem+1px)]">
						<div
							role="checkbox"
							:aria-checked="isSelected(rowValue(row))"
							:aria-label="`Select ${rowValue(row)}`"
							tabindex="0"
							@click.stop.prevent="toggle(rowValue(row))"
							@keydown.enter.stop.prevent="toggle(rowValue(row))"
							@keydown.space.stop.prevent="toggle(rowValue(row))"
						>
							<Checkbox
								:modelValue="isSelected(rowValue(row))"
								class="pointer-events-none"
								tabindex="-1"
								aria-hidden="true"
							/>
						</div>
					</ListCell>
					<ListCell
						v-for="column in columns"
						:key="column.fieldname"
						:class="alignClass(column)"
						v-bind="cellAttrs(row, column)"
						v-on="cellListeners(row, column)"
					>
						<div
							v-if="editing.isEditing(row, column)"
							class="list-cell-editor min-w-0 flex-1"
						>
							<component
								:is="fieldControl(column.field!.fieldtype)"
								v-if="fieldControl"
								:field="column.field"
								:modelValue="editing.draft.value"
								:row="row"
								panel
								openPicker
								@update:modelValue="(value: unknown) => (editing.draft.value = value)"
								@change="(value: unknown) => editing.commit(value)"
							/>
						</div>
						<Checkbox
							v-else-if="inlineFieldtype(column) === 'Check'"
							:modelValue="Boolean(shown[column.fieldname])"
							:disabled="!editing.isEditable(row, column)"
							class="pointer-events-none"
							tabindex="-1"
							:aria-label="column.label"
						/>
						<component
							:is="fieldControl('Rating')"
							v-else-if="fieldControl && inlineFieldtype(column) === 'Rating'"
							:field="ratingField(row, column)"
							:modelValue="shown[column.fieldname]"
							@change="(value: number) => cells.save(row, column, value)"
						/>
						<slot
							v-else
							name="cell"
							:row="shown"
							:column="column"
							:value="valueText(shown[column.fieldname])"
						>
							<div class="truncate text-base text-ink-gray-8">
								{{ valueText(shown[column.fieldname]) }}
							</div>
						</slot>
						<Button
							v-if="editable && column.opensRow && !editing.isEditing(row, column)"
							variant="ghost"
							size="sm"
							class="list-open-row ms-auto shrink-0"
							:data-row-selected="
								editing.cursor.value?.key === rowValue(row) || undefined
							"
							:aria-label="__('Open')"
							@click="onOpenClick(row, $event)"
						>
							<template #icon>
								<span class="lucide-arrow-up-right size-3.5" aria-hidden="true" />
							</template>
						</Button>
						<!-- Shown under the cell while it is selected or hovered, in the tooltip's own surface;
							frappe-ui's Tooltip cannot stay open for a selected cell. -->
						<div
							v-if="editable && cells.errorOf(row, column).length"
							:id="errorId(row, column)"
							class="list-cell-error rounded-4 bg-surface-gray-10 px-2 py-1 text-xs text-ink-base shadow-xl"
							role="tooltip"
						>
							<div v-for="(line, index) in cells.errorOf(row, column)" :key="index">
								{{ line }}
							</div>
						</div>
					</ListCell>
				</ListRow>
			</div>
			<template v-else-if="loading">
				<ListRow v-for="index in SKELETON_ROW_COUNT" :key="index">
					<ListCell />
					<ListCell v-for="column in skeletonColumns" :key="column.fieldname">
						<Skeleton class="h-3 w-full rounded-1" />
					</ListCell>
				</ListRow>
			</template>
			<slot v-else name="empty">
				<div class="flex flex-col items-center gap-1 py-16 text-center">
					<span class="text-base font-medium text-ink-gray-7">No records</span>
				</div>
			</slot>
		</FrappeList>
	</ScrollArea>
</template>

<script setup lang="ts">
import { Button, Checkbox, ScrollArea, Skeleton } from "frappe-ui";
import {
	List as FrappeList,
	ListCell,
	ListHeader,
	ListHeaderCell,
	ListHeaderCellSort,
	ListRow,
} from "frappe-ui/list";
import {
	computed,
	getCurrentInstance,
	inject,
	nextTick,
	onBeforeUpdate,
	ref,
	shallowRef,
	toRef,
	useId,
	watch,
} from "vue";
import type { Component } from "vue";
import { routerKey } from "vue-router";
import { fieldTypeIcon } from "../../components/Fields/fieldTypeIcons";
import type { FieldMeta } from "../../components/Fields/types";
import { translate as __ } from "../../utils/translate";
import type { Sort } from "../../components/SortBy/types";
import { keepsBrowserMenu } from "./cellKeys";
import { columnTracks } from "./columnTracks";
import { directionFor, nextSort } from "./headerSort";
import { INLINE_FIELDTYPES, useCellEditing, valueText } from "./useCellEditing";
import { useCellClipboard } from "./useCellClipboard";
import { useCellFocus } from "./useCellFocus";
import { useCellSave } from "./useCellSave";
import { useColumnResize } from "./useColumnResize";
import { useRowSelection } from "./useRowSelection";
import { useVirtualRows } from "./useVirtualRows";
import type { CellMenu, ColumnResize, ListColumn, ListProps, ListRowData, RowOpen } from "./types";

const props = withDefaults(defineProps<ListProps>(), {
	columns: () => [],
	rows: () => [],
	rowKey: "name",
	loading: false,
	rowHeight: 40,
});

const selection = defineModel<string[]>("selection", { default: () => [] });
const sort = defineModel<Sort[]>("sort", { default: () => [] });

const emit = defineEmits<{
	"column-resize": [payload: ColumnResize];
	"column-reset": [payload: { fieldname: string }];
	/** The open button of an `opensRow` cell, or Ctrl/⌘+Enter on a selected cell; fires before `rowLink` is followed. */
	open: [payload: RowOpen];
	/** A right-click on a cell that does not keep the browser's menu. */
	"cell-menu": [payload: CellMenu];
}>();

defineSlots<{
	/** A column header's content, in place of its label; the sort and the resize handle stay unless the column opts out. */
	"header-cell"?: (props: { column: ListColumn }) => unknown;
	cell?: (props: { row: ListRowData; column: ListColumn; value: string }) => unknown;
	empty?: () => unknown;
}>();

/** The row's own inset; the checkbox column and the last cell sit this far inside it. The checkbox
 *  takes one pixel more, so its box reads level with text, whose ink starts inside its box. */
const ROW_PADDING_X = "0.5rem";
/** An editable list's column gap: its column lines sit in the middle, 8px from the text either side. */
const SHEET_GAP = "1rem";
const SKELETON_ROW_COUNT = 10;
const SKELETON_COLUMN_COUNT = 4;

const scroller = ref<{ viewportElement: HTMLElement | null }>();

defineExpose({
	get viewportElement() {
		return scroller.value?.viewportElement ?? null;
	},
});

// The gutter is where the checkbox and the last cell's text land, so the row bleeds past it.
const paddingInline = computed(() =>
	props.gutter ? `calc(${props.gutter} - ${ROW_PADDING_X})` : undefined
);

// Binding the sort model at mount is what makes the headers sortable, as the molecule's `active`.
const instance = getCurrentInstance();
const sortable = computed(() => "onUpdate:sort" in (instance?.vnode.props ?? {}));
// A right-click keeps the browser's menu unless the host draws its own.
const hasCellMenu = ref(isListening("onCellMenu"));
// A parent render is when a listener can come or go; the vnode's props are not reactive.
onBeforeUpdate(() => (hasCellMenu.value = isListening("onCellMenu")));

function isListening(name: string) {
	return name in (instance?.vnode.props ?? {});
}

const rows = toRef(props, "rows");
const columns = toRef(props, "columns");

// The windowing takes the ScrollArea viewport directly.
const { rows: virtualRows, wrapperProps } = useVirtualRows(rows, {
	rowHeight: () => props.rowHeight,
	scrollContainer: () => scroller.value?.viewportElement ?? null,
});

function rowValue(row: ListRowData) {
	return String(row[props.rowKey]);
}

const { selectAllState, isSelected, toggle, toggleSelectAll } = useRowSelection(
	selection,
	rows,
	toRef(props, "rowKey")
);

const { drafts, resizingFieldname, startResize, resetColumn } = useColumnResize({
	onResize: (fieldname, width) => emit("column-resize", { fieldname, width }),
	onReset: (fieldname) => emit("column-reset", { fieldname }),
});

const skeletonColumns = computed<ListColumn[]>(() => {
	if (columns.value.length) return columns.value;
	return Array.from({ length: SKELETON_COLUMN_COUNT }, (_, index) => ({
		fieldname: `skeleton-${index}`,
		label: "",
	}));
});

const tracks = computed(() =>
	columnTracks(props.loading ? skeletonColumns.value : columns.value, drafts)
);

const editable = computed(() => Boolean(props.saveCell));
const listId = useId();
// The field kit loads once a list edits, so a list that does not keeps it out of its bundle.
const fieldControl = shallowRef<(fieldtype: string) => Component>();
watch(
	editable,
	async (on) => {
		if (!on || fieldControl.value) return;
		const { getFieldComponent } = await import("../../components/Fields/fieldTypes");
		fieldControl.value = getFieldComponent;
	},
	{ immediate: true }
);
const router = inject(routerKey, null);

const cells = useCellSave({
	rowKey: () => props.rowKey,
	saveCell: () => props.saveCell,
});

const editing = useCellEditing({
	rows,
	columns,
	rowKey: () => props.rowKey,
	enabled: () => editable.value,
	canEditCell: () => props.canEditCell,
	cells,
	reveal: revealCell,
	open: openRow,
});

const clipboard = useCellClipboard({
	rows,
	columns,
	parsePaste: () => props.parsePaste,
	cells,
	editing,
});

// A saving cell shows its new value; the row object stays the same when none is.
const renderedRows = computed(() =>
	virtualRows.value.map(({ data }) => ({
		row: data,
		shown: editable.value ? cells.shownRow(data, columns.value) : data,
	}))
);

const body = ref<HTMLElement>();
const cellFocus = useCellFocus({
	body,
	cursorId: editing.cursorId,
	editing: editing.isOpen,
	rendered: () => renderedRows.value,
});

const editingListeners = {
	keydown: editing.onKeydown,
	copy: clipboard.onCopy,
	paste: clipboard.onPaste,
	...cellFocus.listeners,
};

// The body takes focus while the selected cell is out of the window, so the keys still work.
const bodyAttrs = computed(() => (editable.value ? { tabindex: -1, "data-list-body": "" } : {}));

function openRow(row: ListRowData, event: MouseEvent | KeyboardEvent) {
	emit("open", { row, event });
	const follow = !event.defaultPrevented && props.rowLink;
	event.preventDefault();
	if (follow) router?.push(props.rowLink!(row));
}

// A modified click falls through to the row's link, so it opens in a new tab as today.
function onOpenClick(row: ListRowData, event: MouseEvent) {
	if (event.metaKey || event.ctrlKey || event.shiftKey) return;
	event.stopPropagation();
	openRow(row, event);
}

/** A header's icon in an editable list: the column's own, else its field type's. */
function headerIcon(column: ListColumn): string | undefined {
	if (!editable.value) return undefined;
	if (column.icon !== undefined) return column.icon || undefined;
	return column.field ? fieldTypeIcon(column.field) : undefined;
}

/** Scrolls a cell into the window, rows first since only the window's rows are drawn. */
async function revealCell(rowIndex: number, id: string): Promise<HTMLElement | null> {
	const viewport = scroller.value?.viewportElement;
	if (!viewport) return null;
	const header = viewport.querySelector<HTMLElement>('[data-slot="list-header"]');
	const top = rowIndex * props.rowHeight;
	const room = viewport.clientHeight - (header?.offsetHeight ?? 0);
	if (top < viewport.scrollTop) viewport.scrollTop = top;
	else if (top + props.rowHeight > viewport.scrollTop + room) {
		viewport.scrollTop = top + props.rowHeight - room;
	}
	const selector = `[data-list-cell="${CSS.escape(id)}"]`;
	let cell = viewport.querySelector<HTMLElement>(selector);
	if (!cell) {
		await new Promise((resolve) => requestAnimationFrame(resolve));
		await nextTick();
		cell = viewport.querySelector<HTMLElement>(selector);
	}
	if (cell) revealSideways(viewport, cell);
	return cell;
}

function revealSideways(viewport: HTMLElement, cell: HTMLElement) {
	const box = cell.getBoundingClientRect();
	const view = viewport.getBoundingClientRect();
	if (box.left < view.left) viewport.scrollLeft -= view.left - box.left;
	else if (box.right > view.right) viewport.scrollLeft += box.right - view.right;
}

/** Editing marks on a cell; a list without `saveCell` gets none. */
// The list's one Tab stop: the selected cell, or the first cell while none is.
const tabStopId = computed(() => {
	if (editing.cursorId.value) return editing.cursorId.value;
	const [row, column] = [rows.value[0], columns.value[0]];
	return row && column ? cells.cellId(row, column) : null;
});

function errorId(row: ListRowData, column: ListColumn) {
	return `${listId}-error-${encodeURIComponent(cells.cellId(row, column))}`;
}

function cellAttrs(row: ListRowData, column: ListColumn) {
	if (!editable.value) return {};
	const id = cells.cellId(row, column);
	const invalid = cells.errorOf(row, column).length > 0;
	return {
		class: "list-edit-cell list-column-line",
		role: "gridcell",
		tabindex: id === tabStopId.value ? 0 : -1,
		"aria-selected": editing.isCursor(row, column) ? "true" : "false",
		"aria-invalid": invalid ? "true" : undefined,
		"aria-describedby": invalid ? errorId(row, column) : undefined,
		"data-list-cell": id,
		"data-editable": editing.isEditable(row, column) || undefined,
		"data-cursor": editing.isCursor(row, column) || undefined,
		"data-editing": editing.isEditing(row, column) || undefined,
		"data-invalid": cells.errorOf(row, column).length ? "" : undefined,
	};
}

function cellListeners(row: ListRowData, column: ListColumn) {
	const listeners: Record<string, (event: MouseEvent) => void> = {};
	if (editable.value) {
		listeners.click = (event) => editing.onCellClick(row, column, event);
		listeners.focus = () => editing.onCellFocus(row, column);
		listeners.dblclick = () => editing.onCellDoubleClick(row, column);
		// A double click edits; it must not also select the words around it.
		listeners.mousedown = (event) => {
			editing.onCellPress(row, column);
			if (event.detail > 1 && !editing.isEditing(row, column)) event.preventDefault();
		};
	}
	if (hasCellMenu.value) listeners.contextmenu = (event) => onCellMenu(row, column, event);
	return listeners;
}

function onCellMenu(row: ListRowData, column: ListColumn, event: MouseEvent) {
	if (keepsBrowserMenu(event)) return;
	event.preventDefault();
	if (editable.value && !editing.isEditing(row, column)) editing.select(row, column);
	emit("cell-menu", { row, column, event });
}

/** A Check or Rating column in an editable list changes on one click, with no editor. */
function inlineFieldtype(column: ListColumn): string | null {
	const fieldtype = column.field?.fieldtype ?? "";
	return editable.value && column.editable && INLINE_FIELDTYPES.includes(fieldtype)
		? fieldtype
		: null;
}

function ratingField(row: ListRowData, column: ListColumn): FieldMeta {
	const field = column.field!;
	return {
		...field,
		label: undefined,
		description: undefined,
		readOnly: !editing.isEditable(row, column),
	};
}

function alignClass(column: ListColumn) {
	return column.align === "right" ? "justify-end" : "";
}
</script>

<style scoped>
:deep([data-slot="list-header-border"]) {
	grid-column: 2 / -1;
}

:deep([data-slot="list-row"]),
:deep([data-slot="list-header"]) {
	padding-inline-start: 0;
}

/* The handle's line sits on the middle of the column gap, where an editable list draws its line. */
.list-resize-handle {
	right: calc(var(--list-gap, 0.5rem) / -2 - 0.25rem);
}

/* A sheet is a closed table: its row lines and the header's lines run the full width, the
   checkbox lane included, and a line closes it at the top. */
.list-sheet :deep([data-slot="list-header-border"]) {
	grid-column: 1 / -1;
}

.list-sheet > [data-slot="list-header"]::before {
	content: "";
	position: absolute;
	top: 0;
	left: 0;
	right: var(--list-row-padding-x, 0px);
	border-top: 1px solid var(--outline-gray-2);
	pointer-events: none;
}

/* A hovered row keeps the sheet's lines around it, and its surface is square to meet them. */
.list-sheet :deep([data-slot="list-row"]) {
	border-radius: 0;
}

.list-sheet
	:deep([data-slot="list-row"]
		+ [data-slot="list-row"][data-interactive]:hover
		[data-slot="list-divider"]),
.list-sheet
	:deep([data-slot="list-row"][data-interactive]:hover
		+ [data-slot="list-row"]
		[data-slot="list-divider"]) {
	opacity: 1;
}

/* An editable list reads as a sheet: a 1px line in the middle of each column gap, after every data
   column, in the header, the rows and the footer alike. */
.list-column-line {
	position: relative;
	align-self: stretch;
}

.list-column-line::after {
	content: "";
	position: absolute;
	inset-block: 0;
	right: calc(var(--list-gap, 0.5rem) / -2);
	width: 1px;
	background: var(--outline-gray-1);
	pointer-events: none;
}

.list-edit-cell {
	isolation: isolate;
	outline: none;
	cursor: default;
}

/* The selected cell's square ring covers the lines around it: both column lines and both row lines. */
.list-edit-cell::before {
	content: "";
	position: absolute;
	inset: 0 calc(var(--list-gap, 0.5rem) / -2) -1px calc(var(--list-gap, 0.5rem) / -2 - 1px);
	z-index: -1;
	pointer-events: none;
}

.list-edit-cell:is([data-cursor], [data-invalid]) {
	z-index: 1;
}

.list-edit-cell:is([data-cursor], [data-invalid])::after {
	display: none;
}

/* The selected cell keeps the base surface, so it stands out on a hovered or checked row. */
.list-edit-cell[data-cursor]::before {
	background: var(--surface-base);
	box-shadow: inset 0 0 0 2px var(--outline-blue-6);
}

.list-edit-cell[data-editing] {
	user-select: text;
}

.list-edit-cell[data-editing]::before {
	background: var(--surface-base);
}

.list-edit-cell[data-invalid]::before {
	background: var(--surface-red-1);
	box-shadow: inset 0 0 0 2px var(--outline-red-5);
}

.list-cell-error {
	position: absolute;
	top: 100%;
	left: calc(var(--list-gap, 0.5rem) / -2 - 1px);
	display: none;
	max-width: 20rem;
	margin-top: 2px;
	pointer-events: none;
}

.list-edit-cell[data-invalid]:is([data-cursor], :hover) {
	z-index: 4;
}

.list-edit-cell[data-invalid]:is([data-cursor], :hover) > .list-cell-error {
	display: block;
}

/* The open button shows on the hovered row and on the selected row. */
.list-open-row:not([data-row-selected], :focus-visible) {
	opacity: 0;
}

:deep([data-slot="list-row"]:hover) .list-open-row {
	opacity: 1;
}

/* The editor is the field kit's control with its own box stripped, so the value keeps its lane. */
.list-cell-editor :deep(input),
.list-cell-editor :deep(textarea),
.list-cell-editor :deep([data-slot="trigger"]:not(img)) {
	height: auto;
	min-height: 0;
	padding-inline: 0;
	border: 0;
	background: transparent;
	box-shadow: none;
	outline: none;
}

.justify-end > .list-cell-editor :deep(input),
.justify-end > .list-cell-editor :deep(textarea) {
	text-align: right;
}

/* Without size containment the `fr` tracks resize whenever virtual scrolling swaps the
   mounted rows, since cell text feeds the list's max-content width. */
:deep([data-slot="list-cell"]) {
	contain: inline-size;
}
</style>
