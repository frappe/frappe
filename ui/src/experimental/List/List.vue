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
			:style="{ '--list-row-padding-x': ROW_PADDING_X, paddingInline }"
			class="flex w-max min-w-full flex-col"
		>
			<ListHeader ref="header" class="group sticky top-0 z-10 bg-surface-base">
				<div class="flex items-center ps-[calc(0.5rem+1px)]" role="columnheader">
					<Checkbox
						:modelValue="selectAllState === 'all'"
						:indeterminate="selectAllState === 'some'"
						aria-label="Select all"
						@update:modelValue="toggleSelectAll"
					/>
				</div>
				<!-- A right-click opens the column's menu (none on a phone); a left-click still sorts. -->
				<ActionContextMenu
					v-for="(column, index) in columns"
					:key="column.fieldname"
					v-slot="{ close }"
					:groups="headerMenus[index]"
					@update:open="(isOpen: boolean) => (menuFieldname = isOpen ? column.fieldname : null)"
				>
					<!-- A right-click leaves focus where it was: the menu gives focus back on close,
					     and on the sort button that would open its tooltip. A press that moves
					     drags the column (no touch scroll on such a header). -->
					<div
						class="relative flex min-w-0 grow"
						:class="[
							alignClass(column),
							menuFieldname === column.fieldname && OPEN_CELL,
							isDraggable(column) && 'touch-none select-none',
							drag?.fieldname === column.fieldname && 'opacity-40',
						]"
						:style="columnStyle(column.fieldname)"
						:data-drag-column="isDraggable(column) ? column.fieldname : undefined"
						@mousedown="(event: MouseEvent) => event.button === 2 && event.preventDefault()"
						@pointerdown="isDraggable(column) && startDrag(column, $event)"
						@contextmenu="closeMenu = close"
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
						<!-- The handle sits in the column gap, so a right-aligned label stays clear of it.
						     Its line keeps the whole gap from the next label, at the column's edge; after
						     a right-aligned label, which ends at that edge, it sits mid-gap. -->
						<span
							v-if="column.resizable !== false"
							class="absolute inset-y-0 -right-2 flex w-2 cursor-col-resize items-center"
							:class="[
								column.align === 'right' ? 'justify-center' : 'justify-start',
								drag && 'invisible',
							]"
							@pointerdown.stop.prevent="startResize(column, $event)"
							@dblclick.stop.prevent="resetColumn(column)"
						>
							<span
								class="h-4 border-l border-outline-gray-2 opacity-0 transition-opacity group-hover:opacity-100"
								:class="{
									'-ms-px': column.align !== 'right',
									'opacity-100': resizingFieldname === column.fieldname,
								}"
							/>
						</span>
					</div>
				</ActionContextMenu>
			</ListHeader>

			<div v-if="rows.length" ref="rowsWrapper" v-bind="wrapperProps" role="presentation">
				<ListRow
					v-for="{ data: row } in virtualRows"
					:key="rowValue(row)"
					:value="rowValue(row)"
					:route="rowLink?.(row)"
					:data-keyboard-row="isKeyboardRow(rowValue(row)) || undefined"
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
						:class="[
							alignClass(column),
							drag?.fieldname === column.fieldname && 'opacity-40',
						]"
						:style="columnStyle(column.fieldname)"
					>
						<slot
							name="cell"
							:row="row"
							:column="column"
							:value="cellText(row, column)"
						>
							<div class="truncate text-base text-ink-gray-8">
								{{ cellText(row, column) }}
							</div>
						</slot>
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
		<ListColumnDragLayer :drag="drag" />
		<ListColumnPicker
			v-if="listensTo('column-insert')"
			ref="columnPicker"
			:columns="insertableColumns ?? []"
			@pick="insertColumn"
		/>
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
import { camelize, computed, getCurrentInstance, ref, toHandlerKey, toRef } from "vue";
import { useRouter } from "vue-router";
import ActionContextMenu from "../../components/ActionMenu/ActionContextMenu.vue";
import { usePhone } from "../../composables/usePhone";
import type { Column } from "../../components/ColumnSettings/types";
import type { Sort } from "../../components/SortBy/types";
import ListColumnDragLayer from "./ListColumnDragLayer.vue";
import ListColumnPicker from "./ListColumnPicker.vue";
import { columnTracks } from "./columnTracks";
import { headerMenuGroups, type HeaderMenuHost } from "./headerMenu";
import { directionFor, nextSort } from "./headerSort";
import { useColumnDrag } from "./useColumnDrag";
import { useColumnResize } from "./useColumnResize";
import { useKeyboardRow } from "./useKeyboardRow";
import { useRowSelection } from "./useRowSelection";
import { useVirtualRows } from "./useVirtualRows";
import type {
	ColumnInsert,
	ColumnMove,
	ColumnResize,
	ColumnSide,
	HeaderMenuEvent,
	ListColumn,
	ListProps,
	ListRowData,
} from "./types";

const props = withDefaults(defineProps<ListProps>(), {
	columns: () => [],
	rows: () => [],
	rowKey: "name",
	loading: false,
	rowHeight: 40,
});

const selection = defineModel<string[]>("selection", { default: () => [] });
const sort = defineModel<Sort[]>("sort", { default: () => [] });
/** The row the host's keys move and open (its key); the List binds no key itself. */
const keyboardRow = defineModel<string | null>("keyboardRow", { default: null });

const emit = defineEmits<{
	"column-resize": [payload: ColumnResize];
	"column-reset": [payload: { fieldname: string }];
	"column-filter": [payload: { fieldname: string }];
	"column-group-by": [payload: { fieldname: string }];
	"column-insert": [payload: ColumnInsert];
	"column-move": [payload: ColumnMove];
	"column-hide": [payload: { fieldname: string }];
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
const SKELETON_ROW_COUNT = 10;
const SKELETON_COLUMN_COUNT = 4;
/** An open menu's header cell keeps its hover look with no box: a darker label, its sort glyph shown. */
const OPEN_CELL = "text-ink-gray-8 [&_button]:text-ink-gray-8 [&_button_span]:opacity-100";

const scroller = ref<{ viewportElement: HTMLElement | null }>();

defineExpose({
	get viewportElement() {
		return scroller.value?.viewportElement ?? null;
	},
	/** Moves the keyboard row one row down (1) or up (-1) and scrolls it into view. */
	moveKeyboardRow: (delta: 1 | -1) => moveKeyboardRow(delta),
	/** Opens the keyboard row as a click on it does; `newTab` opens its link in a new tab. */
	openKeyboardRow: (options?: { newTab?: boolean }) => openKeyboardRow(options),
});

// The gutter is where the checkbox and the last cell's text land, so the row bleeds past it.
const paddingInline = computed(() =>
	props.gutter ? `calc(${props.gutter} - ${ROW_PADDING_X})` : undefined
);

// Binding the sort model at mount is what makes the headers sortable, as the molecule's `active`.
const instance = getCurrentInstance();
const sortable = computed(() => "onUpdate:sort" in (instance?.vnode.props ?? {}));

/** The host listens to a header menu event, so the menu offers it. */
function listensTo(event: HeaderMenuEvent) {
	const listeners = instance?.vnode.props ?? {};
	return !!(listeners[toHandlerKey(camelize(event))] ?? listeners[toHandlerKey(event)]);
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

const menuFieldname = ref<string | null>(null);
let closeMenu: (() => void) | undefined;

const headerMenus = computed(() => {
	const host: HeaderMenuHost = {
		sort,
		isSortable: sortable.value,
		fieldnames: columns.value
			.filter((column) => column.menu !== false)
			.map((column) => column.fieldname),
		canFilter: (fieldname) => props.filterableFieldnames?.includes(fieldname) ?? true,
		canGroup: (fieldname) => !!props.groupByFieldnames?.includes(fieldname),
		groupedFieldname: props.groupedFieldname,
		hasInsertableColumns: !!props.insertableColumns?.length,
		listensTo,
		emit: emit as HeaderMenuHost["emit"],
		resetColumn,
		openPicker,
	};
	return columns.value.map((column) => headerMenuGroups(column, host));
});

const isPhone = usePhone();
const header = ref<{ $el: HTMLElement }>();
const { drag, startDrag, columnStyle } = useColumnDrag({
	header: () => header.value?.$el ?? null,
	viewport: () => scroller.value?.viewportElement ?? null,
	onDrop: (fieldname, before) => emit("column-move", { fieldname, before }),
});

function isDraggable(column: ListColumn) {
	return !isPhone.value && column.menu !== false && listensTo("column-move");
}

const router = useRouter();
const rowsWrapper = ref<HTMLElement>();

const {
	isKeyboardRow,
	move: moveKeyboardRow,
	open: openKeyboardRow,
} = useKeyboardRow(keyboardRow, {
	keys: () => rows.value.map(rowValue),
	enabled: () => !isPhone.value,
	viewport: () => scroller.value?.viewportElement ?? null,
	rowBox: getRowBox,
	stickyTop: () => header.value?.$el.offsetHeight ?? 0,
	isMounted: () => !!getKeyboardRowElement(),
	open: openRow,
});

// virtual rows may not be mounted: a row's place comes from where the rows start
function getRowBox(index: number) {
	const viewport = scroller.value?.viewportElement;
	const wrapper = rowsWrapper.value;
	if (!viewport || !wrapper) return null;
	const offset = parseFloat(wrapper.style.marginTop) || 0;
	const start =
		wrapper.getBoundingClientRect().top -
		viewport.getBoundingClientRect().top +
		viewport.scrollTop -
		offset;
	return { top: start + index * props.rowHeight, height: props.rowHeight };
}

function openRow(key: string, { newTab }: { newTab: boolean }) {
	const row = rows.value.find((candidate) => rowValue(candidate) === key);
	if (!row || !props.rowLink) return;
	if (newTab) {
		window.open(router.resolve(props.rowLink(row)).href, "_blank", "noopener");
		return;
	}
	// the keyboard row may have moved while the open waited for its row to be drawn
	const element = keyboardRow.value === key ? getKeyboardRowElement() : null;
	if (element) element.click();
	else router.push(props.rowLink(row));
}

function getKeyboardRowElement() {
	return (
		scroller.value?.viewportElement?.querySelector<HTMLElement>(
			"[data-slot='list-row'][data-keyboard-row]"
		) ?? null
	);
}

const columnPicker = ref<InstanceType<typeof ListColumnPicker>>();
let insertAt: { fieldname: string; side: ColumnSide } | null = null;

function openPicker(column: ListColumn, side: ColumnSide) {
	insertAt = { fieldname: column.fieldname, side };
	columnPicker.value?.openBesideFocusedRow();
}

function insertColumn(field: Column) {
	if (!insertAt) return;
	emit("column-insert", { ...insertAt, field });
	closeMenu?.();
}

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

function cellText(row: ListRowData, column: ListColumn): string {
	const value = row[column.fieldname];
	if (value && typeof value === "object") {
		return String((value as { label?: unknown }).label ?? "");
	}
	return value == null ? "" : String(value);
}

function alignClass(column: ListColumn) {
	return column.align === "right" ? "justify-end" : "";
}
</script>

<style>
/* The keyboard row: the row's hover surface and a bar on its leading edge, inside its
   rounded box. Unscoped, so a host drawing its own rows (a grouped list) marks a row
   with the attribute and gets the same look. */
[data-slot="list-row"][data-keyboard-row] {
	background-color: var(--surface-gray-1);
}

[data-slot="list-row"][data-keyboard-row]::before {
	content: "";
	position: absolute;
	inset: 0;
	border-inline-start: 2px solid var(--ink-gray-9);
	border-radius: inherit;
	pointer-events: none;
}

[data-slot="list-row"][data-keyboard-row] [data-slot="list-divider"],
[data-slot="list-row"][data-keyboard-row] + [data-slot="list-row"] [data-slot="list-divider"] {
	opacity: 0;
}
</style>

<style scoped>
:deep([data-slot="list-header-border"]) {
	grid-column: 2 / -1;
}

:deep([data-slot="list-row"]),
:deep([data-slot="list-header"]) {
	padding-inline-start: 0;
}

/* Without size containment the `fr` tracks resize whenever virtual scrolling swaps the
   mounted rows, since cell text feeds the list's max-content width. */
:deep([data-slot="list-cell"]) {
	contain: inline-size;
}
</style>
