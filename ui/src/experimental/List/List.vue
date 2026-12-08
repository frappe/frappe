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
			divider="inset"
			:columns="tracks"
			:rowHeight="rowHeight"
			:style="{
				'--list-row-padding-x': ROW_PADDING_X,
				'--list-sticky-start': paddingInline ?? '0px',
				'--list-scroll-x': stickyFirstColumn ? `${scrollLeft}px` : undefined,
				paddingInline,
			}"
			:data-sticky-first="stickyFirstColumn || undefined"
			:data-scrolled-x="scrollLeft > 0 || undefined"
			class="flex w-max min-w-full flex-col"
			v-bind="editable ? { role: 'grid' } : {}"
		>
			<ListHeader class="group sticky top-0 z-10 bg-surface-base">
				<div
					class="flex items-center ps-[calc(0.5rem+1px)]"
					:class="stickyClass(-1)"
					role="columnheader"
				>
					<Checkbox
						:modelValue="selectAllState === 'all'"
						:indeterminate="selectAllState === 'some'"
						aria-label="Select all"
						@update:modelValue="toggleSelectAll"
					/>
				</div>
				<div
					v-for="(column, index) in columns"
					:key="column.fieldname"
					class="relative flex min-w-0"
					:class="[alignClass(column), stickyClass(index)]"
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
				<div v-if="$slots['header-suffix']" class="flex items-center justify-center">
					<slot name="header-suffix" />
				</div>
			</ListHeader>

			<!-- Rows, then the footer, are one branch: the loading rows and the empty state are the others. -->
			<template v-if="rows.length">
				<div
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
						<ListCell class="ps-[calc(0.5rem+1px)]" :class="stickyClass(-1)">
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
							v-for="(column, index) in columns"
							:key="column.fieldname"
							:class="[alignClass(column), stickyClass(index)]"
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
							<!-- Shown under the cell while it is selected or hovered, in the tooltip's own surface;
							frappe-ui's Tooltip cannot stay open for a selected cell. -->
							<div
								v-if="editable && cells.errorOf(row, column).length"
								:id="errorId(row, column)"
								class="list-cell-error rounded-4 bg-surface-gray-10 px-2 py-1 text-xs text-ink-base shadow-xl"
								role="tooltip"
							>
								<div
									v-for="(line, index) in cells.errorOf(row, column)"
									:key="index"
								>
									{{ line }}
								</div>
							</div>
						</ListCell>
					</ListRow>
				</div>
				<div
					v-if="$slots['column-footer']"
					ref="footer"
					class="list-footer sticky bottom-0 z-10 bg-surface-base text-sm text-ink-gray-5"
					:style="{ gridTemplateColumns: tracks.join(' '), height: `${rowHeight}px` }"
					role="row"
				>
					<div :class="stickyClass(-1)" />
					<div
						v-for="(column, index) in columns"
						:key="column.fieldname"
						class="flex min-w-0 items-center"
						:class="[alignClass(column), stickyClass(index)]"
						role="cell"
					>
						<slot name="column-footer" :column="column" />
					</div>
					<div class="list-footer-border" aria-hidden="true" />
				</div>
			</template>
			<template v-else-if="loading">
				<ListRow v-for="index in SKELETON_ROW_COUNT" :key="index">
					<ListCell :class="stickyClass(-1)" />
					<ListCell
						v-for="(column, columnIndex) in skeletonColumns"
						:key="column.fieldname"
						:class="stickyClass(columnIndex)"
					>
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
import { Checkbox, ScrollArea, Skeleton } from "frappe-ui";
import {
	List as FrappeList,
	ListCell,
	ListHeader,
	ListHeaderCell,
	ListHeaderCellSort,
	ListRow,
} from "frappe-ui/list";
import { useEventListener } from "@vueuse/core";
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
	useSlots,
	watch,
} from "vue";
import type { Component } from "vue";
import { routerKey } from "vue-router";
import type { FieldMeta } from "../../components/Fields/types";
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
	/** A click on an `opensRow` cell, or Ctrl/⌘+Enter on a selected cell; fires before `rowLink` is followed. */
	open: [payload: RowOpen];
	/** A right-click on a cell that does not keep the browser's menu. */
	"cell-menu": [payload: CellMenu];
}>();

defineSlots<{
	/** A column header's content, in place of its label; the sort and the resize handle stay unless the column opts out. */
	"header-cell"?: (props: { column: ListColumn }) => unknown;
	cell?: (props: { row: ListRowData; column: ListColumn; value: string }) => unknown;
	empty?: () => unknown;
	/** One cell of a row kept at the bottom, on the column's track, such as a calculation. */
	"column-footer"?: (props: { column: ListColumn }) => unknown;
	/** A lane after the last column in the header, such as an add-column button. */
	"header-suffix"?: () => unknown;
}>();

/** The row's own inset; the checkbox column and the last cell sit this far inside it. The checkbox
 *  takes one pixel more, so its box reads level with text, whose ink starts inside its box. */
const ROW_PADDING_X = "0.5rem";
const SKELETON_ROW_COUNT = 10;
const SKELETON_COLUMN_COUNT = 4;

const scroller = ref<{ viewportElement: HTMLElement | null }>();
const footer = ref<HTMLElement>();
const slots = useSlots();
// Slots are not reactive; a parent render is when a slot can come or go.
const hasHeaderSuffix = ref(Boolean(slots["header-suffix"]));
onBeforeUpdate(() => (hasHeaderSuffix.value = Boolean(slots["header-suffix"])));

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
	columnTracks(props.loading ? skeletonColumns.value : columns.value, drafts, {
		suffix: hasHeaderSuffix.value,
	})
);

// The checkbox lane is -1; the first column is 0.
function stickyClass(index: number) {
	if (!props.stickyFirstColumn || index > 0) return undefined;
	return index < 0 ? "list-sticky list-sticky-check" : "list-sticky list-sticky-first";
}

const scrollLeft = ref(0);
useEventListener(
	() => (props.stickyFirstColumn ? scroller.value?.viewportElement : null),
	"scroll",
	(event: Event) => (scrollLeft.value = (event.target as HTMLElement).scrollLeft)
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

/** Scrolls a cell into the window, rows first since only the window's rows are drawn. */
async function revealCell(rowIndex: number, id: string): Promise<HTMLElement | null> {
	const viewport = scroller.value?.viewportElement;
	if (!viewport) return null;
	const header = viewport.querySelector<HTMLElement>('[data-slot="list-header"]');
	const top = rowIndex * props.rowHeight;
	const room =
		viewport.clientHeight - (header?.offsetHeight ?? 0) - (footer.value?.offsetHeight ?? 0);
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

/** Scrolls a cell clear of the viewport's edges, and of the sticky first column. */
function revealSideways(viewport: HTMLElement, cell: HTMLElement) {
	const box = cell.getBoundingClientRect();
	const view = viewport.getBoundingClientRect();
	const sticky = cell.classList.contains("list-sticky")
		? null
		: cell.parentElement?.querySelector(".list-sticky-first");
	const left = sticky ? sticky.getBoundingClientRect().right : view.left;
	if (box.left < left) viewport.scrollLeft -= left - box.left;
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
		class: "list-edit-cell",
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

/* Cell states, on a surface rounded 6px and inset 4px from the row's top and bottom. Its sides
   stop 1px short of the middle of the column gap, so neighbours never touch and text keeps its
   lane. Read-only cells get no hover surface. */
.list-edit-cell {
	position: relative;
	isolation: isolate;
	align-self: stretch;
	outline: none;
	cursor: default;
}

.list-edit-cell::before {
	content: "";
	position: absolute;
	inset: 4px calc(var(--list-gap, 0.5rem) / -2 + 1px);
	z-index: -1;
	border-radius: 6px;
	pointer-events: none;
}

.list-edit-cell[data-editable]:not([data-cursor], [data-invalid]):hover::before {
	background: var(--surface-gray-3);
}

/* The selected cell keeps the base surface, so it stands out on a hovered or checked row. */
.list-edit-cell[data-cursor]::before {
	background: var(--surface-base);
	box-shadow: inset 0 0 0 1.5px var(--outline-gray-4);
}

.list-edit-cell[data-editing] {
	user-select: text;
}

.list-edit-cell[data-editing]::before {
	box-shadow: inset 0 0 0 1.5px var(--outline-gray-4), 0 1px 3px rgb(0 0 0 / 0.1);
}

.list-edit-cell[data-invalid]::before {
	background: var(--surface-red-1);
	box-shadow: inset 0 0 0 1.5px var(--outline-red-5);
}

.list-cell-error {
	position: absolute;
	top: calc(100% - 4px);
	left: calc(var(--list-gap, 0.5rem) / -2 + 1px);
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

/* The footer row takes the header's geometry: the same tracks, gap and inset, and a line on the
   lanes the header's own line uses. */
.list-footer {
	position: sticky;
	display: grid;
	align-items: stretch;
	column-gap: var(--list-gap, 0.5rem);
	padding-inline-end: var(--list-row-padding-x, 0px);
}

.list-footer-border {
	position: absolute;
	top: 0;
	inset-inline: 0;
	grid-column: 2 / -1;
	border-top: 1px solid var(--outline-gray-1);
	pointer-events: none;
}

/* A sticky cell is opaque. The checkbox lane fills the gap after it, and the first column fills
   its gap up to the middle, where its line is: the pinned area ends there. A hovered link row lends
   its surface. */
.list-sticky {
	position: sticky;
	z-index: 2;
	align-self: stretch;
	background-color: var(--list-sticky-surface, var(--surface-base));
}

.list-sticky-check {
	left: var(--list-sticky-start);
	box-shadow: var(--list-gap, 0.5rem) 0 0 0 var(--list-sticky-surface, var(--surface-base));
}

/* A square mask over the gutter, so a scrolled row's surface never shows left of the lanes. */
.list-sticky-check::before {
	content: "";
	position: absolute;
	inset-block: 0;
	right: 100%;
	width: var(--list-sticky-start);
	background: var(--surface-base);
	pointer-events: none;
}

.list-sticky-first {
	left: calc(var(--list-sticky-start) + 2rem + var(--list-gap, 0.5rem));
	box-shadow: calc(var(--list-gap, 0.5rem) / 2) 0 0 0
		var(--list-sticky-surface, var(--surface-base));
}

/* Scrolled sideways, a soft shadow falls past the pinned area's line. */
[data-scrolled-x] .list-sticky-first {
	box-shadow: calc(var(--list-gap, 0.5rem) / 2) 0 0 0
			var(--list-sticky-surface, var(--surface-base)),
		calc(var(--list-gap, 0.5rem) / 2 + 6px) 0 12px -6px rgb(0 0 0 / 0.12);
}

/* Scrolled sideways, a 1px line ends the pinned area, in the middle of the first column's gap. */
[data-scrolled-x] .list-sticky-first::after {
	content: "";
	position: absolute;
	inset-block: 0;
	right: calc(var(--list-gap, 0.5rem) / -2);
	width: 1px;
	background: var(--outline-gray-2);
	pointer-events: none;
}

:deep([data-slot="list-row"][data-interactive]:hover) {
	--list-sticky-surface: var(--surface-gray-1);
}

@media (min-width: 640px) {
	:deep([data-slot="list-row"]) > .list-sticky-check {
		border-start-start-radius: 10px;
		border-end-start-radius: 10px;
	}
}

/* The lines draw over the sticky first column, and are cut where the row has scrolled past its
   start, so they always begin on the first column's lane. */
[data-sticky-first] :deep([data-slot="list-divider"]),
[data-sticky-first] :deep([data-slot="list-header-border"]),
[data-sticky-first] .list-footer-border {
	z-index: 3;
	clip-path: inset(-1px 0 -1px var(--list-scroll-x, 0px));
}

/* Without size containment the `fr` tracks resize whenever virtual scrolling swaps the
   mounted rows, since cell text feeds the list's max-content width. */
:deep([data-slot="list-cell"]) {
	contain: inline-size;
}
</style>
