<template>
	<!-- The grid is a multi-element control (table + row actions), so the wrapper
	     itself is the labelled region (`role="group"`, fieldset/legend style) rather
	     than wiring aria onto one inner element. `labelledBy`/`describedBy` reference
	     the InputLabel/InputDescription/InputError ids below, so they're functional,
	     not decorative; `dataAttrs` carries `data-state="invalid"` etc. for styling. -->
	<div
		class="flex flex-col gap-2"
		role="group"
		:aria-labelledby="labelledBy"
		:aria-describedby="describedBy"
		:aria-errormessage="hasError ? errorMessageId : undefined"
		:aria-invalid="hasError || undefined"
		data-slot="control"
		v-bind="dataAttrs"
	>
		<!-- Label / description / error / required all come from frappe-ui's labeling
		     primitives so the markup, typography, spacing, and `*` match every
		     FormLayout field. -->
		<InputLabel
			v-if="label"
			:id="labelId"
			:label="label"
			:required="required"
			class="text-p-sm-medium text-ink-gray-7"
		/>

		<div
			v-if="columns.length"
			class="relative isolate overflow-hidden rounded-4 border border-outline-gray-2"
			:class="{ 'grid-read-cells': cellsReadOnly }"
		>
			<!-- Scroller + shadows share a `relative` box so the shadows clamp to the
			     header/rows and don't bleed over the empty state below. -->
			<div class="relative">
				<!-- Header and rows share this scroller so they pan together. -->
				<div
					ref="scroller"
					class="grid-scroller overflow-x-auto"
					@scroll="updateScrollShadows"
					@keydown.capture="onCellKeydown"
					@paste="onCellPaste"
				>
					<!-- Header -->
					<div
						class="grid items-stretch bg-surface-gray-2 text-sm text-ink-gray-5"
						:style="{ gridTemplateColumns: templateColumns, minWidth: gridMinWidth }"
					>
						<div
							v-if="!disabled"
							class="sticky left-0 z-10 flex items-center justify-center border-r border-outline-gray-2 bg-surface-gray-2"
							:style="{ left: '0' }"
						>
							<Checkbox
								:modelValue="allSelected"
								aria-label="Select all"
								@update:modelValue="
									(checked: unknown) => toggleAll(checked as boolean)
								"
							/>
						</div>
						<div
							class="sticky z-10 flex items-center justify-center border-r border-outline-gray-2 bg-surface-gray-2 py-2"
							:style="{ left: numberColLeft }"
						>
							#
						</div>
						<div
							v-for="(col, i) in columns"
							:key="col.fieldname"
							class="relative truncate px-2 py-2"
							:class="[
								alignClass(col.align),
								{ 'border-r border-outline-gray-2': i < columns.length - 1 },
							]"
							:title="col.label"
						>
							{{ col.label ?? col.fieldname }}
							<span v-if="col.reqd" class="text-ink-red-5">*</span>
							<!-- Drag the right edge to resize this column. -->
							<span
								class="grid-col-resize"
								:class="{ 'is-resizing': resizingIndex === i }"
								@mousedown="startResize(i, $event)"
							/>
						</div>
						<!-- Above the row menus: the host's column settings, such as a gear. -->
						<div
							class="sticky right-0 z-10 flex items-center justify-center border-l border-outline-gray-2 bg-surface-gray-2"
							:style="{ right: '0' }"
						>
							<slot name="settings" />
						</div>
					</div>

					<!-- Rows -->
					<ContextMenu v-if="rows.length" :options="contextMenu">
						<div>
							<Draggable
								:modelValue="rows"
								:item-key="keyOf"
								:disabled="disabled"
								handle=".grid-drag-handle"
								tag="div"
								@update:modelValue="reorder"
							>
								<template #item="{ element: row, index: rowIndex }">
									<div
										class="grid-row grid items-stretch border-t border-outline-gray-2 bg-surface-base"
										:class="{ 'cursor-pointer': cellsReadOnly }"
										:data-name="row.name || row[ROW_ID]"
										:data-idx="rowIndex + 1"
										:style="{
											gridTemplateColumns: templateColumns,
											minWidth: gridMinWidth,
										}"
										@click="onRowClick(row, rowIndex)"
										@contextmenu="contextRowIndex = rowIndex"
									>
										<div
											v-if="!disabled"
											class="sticky left-0 z-10 flex items-center justify-center border-r border-outline-gray-2 bg-surface-base"
											:style="{ left: '0' }"
											@click.stop
										>
											<Checkbox
												:modelValue="isSelected(row)"
												:aria-label="`Select row ${rowIndex + 1}`"
												@update:modelValue="
													(checked: unknown) =>
														setRow(row, checked as boolean)
												"
											/>
										</div>
										<div
											class="sticky z-10 flex items-center justify-center border-r border-outline-gray-2 bg-surface-base py-2 text-sm text-ink-gray-7"
											:class="{ 'grid-drag-handle cursor-grab': !disabled }"
											:style="{ left: numberColLeft }"
											:title="disabled ? undefined : 'Drag to reorder'"
											@click="rowClickEdits && $event.stopPropagation()"
										>
											{{ rowIndex + 1 }}
										</div>
										<Tooltip v-for="(col, i) in columns" :key="col.fieldname">
											<div
												class="grid-cell flex min-w-0 items-stretch"
												:data-fieldname="col.fieldname"
												:data-fieldtype="col.fieldtype"
												:data-invalid="
													cellErrorLines(row, col).length
														? ''
														: undefined
												"
												:class="[
													alignClass(col.align),
													{
														'border-r border-outline-gray-2':
															i < columns.length - 1,
													},
												]"
											>
												<slot
													name="cell"
													:row="row"
													:column="col"
													:index="rowIndex"
													:value="row[col.fieldname]"
													:update="(v: any) => updateCell(rowIndex, col, v)"
													:commit="(v: any) => commitCell(rowIndex, col, v)"
												>
													<span
														class="truncate px-2 py-1 text-sm text-ink-gray-7"
													>
														{{ row[col.fieldname] }}
													</span>
												</slot>
											</div>
											<template
												v-if="cellErrorLines(row, col).length"
												#content
											>
												<div
													v-for="(line, n) in cellErrorLines(row, col)"
													:key="n"
												>
													{{ line }}
												</div>
											</template>
										</Tooltip>
										<div
											class="sticky right-0 z-10 flex items-center justify-center border-l border-outline-gray-2 bg-surface-base"
											:style="{ right: '0' }"
											@click.stop
										>
											<Dropdown :options="rowMenuOptions(row, rowIndex)">
												<Button
													variant="ghost"
													icon="lucide-ellipsis"
													:aria-label="__('Row Actions')"
												/>
											</Dropdown>
										</div>
									</div>
								</template>
							</Draggable>
						</div>
					</ContextMenu>
				</div>

				<!-- Scroll shadows: full-height strips pinned just inside the frozen
			     columns and outside the scroller, so they stay put while the grid pans. -->
				<div
					class="grid-scroll-shadow grid-scroll-shadow-left"
					:class="{ 'is-visible': canScrollLeft }"
					:style="{ left: leftShadowOffset }"
				/>
				<div
					class="grid-scroll-shadow grid-scroll-shadow-right"
					:class="{ 'is-visible': canScrollRight }"
					:style="{ right: SIDE_COL_WIDTH }"
				/>
			</div>

			<!-- Empty state sits outside the scroller so "No rows" stays centred in view
			     instead of scrolling off when the columns overflow. -->
			<div
				v-if="!rows.length"
				class="border-t border-outline-gray-2 p-4 text-center text-sm text-ink-gray-4"
			>
				No rows
			</div>
		</div>

		<!-- No columns (e.g. child meta absent, or the host hid them all): settings stay reachable. -->
		<div v-else class="flex items-center justify-between gap-2 text-sm text-ink-gray-4">
			No columns to display
			<slot name="settings" />
		</div>

		<div v-if="showActions" class="flex gap-2">
			<Button
				v-if="!cannotAddRows"
				label="Add Row"
				icon-left="lucide-plus"
				@click="addRow"
			/>
			<Button
				v-if="canDeleteSelected"
				theme="red"
				variant="subtle"
				:label="`Delete (${selectedCount})`"
				icon-left="lucide-trash-2"
				@click="deleteSelected"
			/>
		</div>

		<!-- Help text and validation error sit below the control. `showDescription`
		     hides the description while an error is shown (frappe-ui convention). -->
		<InputDescription v-if="showDescription" :id="descriptionId" :description="description">
			<slot name="description">{{ description }}</slot>
		</InputDescription>
		<InputError v-if="hasError" :id="errorMessageId" :lines="errorLines" />
	</div>
</template>

<script setup lang="ts" generic="T extends GridColumn">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { Button, Checkbox, ContextMenu, Dropdown, Tooltip } from "frappe-ui";
import {
	InputLabel,
	InputDescription,
	InputError,
	useInputLabeling,
} from "frappe-ui/experimental";
// @ts-ignore — vuedraggable ships no bundled types
import Draggable from "vuedraggable";
import { ROW_ID, copyRow, identify, rowKey } from "../Fields/rowIdentity";
import { arrowStep, cellAt, focusCell, moveFocus, rowShortcut } from "./cellNavigation";
import type { CellAt, RowAction } from "./cellNavigation";
import { acceptsPaste, isBlock, parseBlock, planPaste } from "./pasteBlock";
import type { PastePlan } from "./pasteBlock";
import { translate as __ } from "../../utils/translate";
import { menuOptions } from "../ActionMenu/menuOptions";
import type { ActionMenuItem } from "../ActionMenu/types";
import type { GridColumn, GridEmits, GridProps, GridSlots } from "./types";

// Mirrors frappe-ui's `FrappeUIError` (an `Error` whose `messages?: string[]`
// render as stacked lines). Declared locally — the type isn't re-exported from
// `frappe-ui/experimental` — and is structurally compatible with what the composable
// expects.
// `columns: T[]` (not `GridProps.columns`) so a caller passing `MyColumn[]` gets
// `MyColumn` back in the `#cell` slot; the rest of the contract is the concrete,
// schema-extractable `GridProps`.
const props = defineProps<Omit<GridProps, "columns"> & { columns: T[] }>();

const emit = defineEmits<GridEmits>();

// Canonical labeling state: stable ids, error parsing, hide-description-on-error,
// plus the aria associations (`labelledBy`/`describedBy`) and `dataAttrs` the
// wrapper applies as a `role="group"` region. `disabled` feeds `data-disabled`.
const {
	labelId,
	descriptionId,
	errorMessageId,
	labelledBy,
	describedBy,
	hasError,
	errorLines,
	showDescription,
	dataAttrs,
} = useInputLabeling(props, { disabled: () => props.disabled });

// Rows array. The slot's `update` writes it live; `commit` also emits `change`.
const rows = defineModel<Record<string, any>[]>({ default: () => [] });

defineSlots<GridSlots<T>>();

// Per-column track widths: `null` = flexible (`minmax`), a number = fixed px. Seeded
// from the column's `width`, overridden by a drag. Re-seeding on a columns change
// keeps existing drags (the drag wins over `width`) and adds/drops by index.
const MIN_COL_WIDTH = 48;
// Below this a flexible column stops shrinking and the grid scrolls sideways.
const FLEX_COL_MIN = 128;
const colWidths = ref<(number | null)[]>([]);
const flexMin = (i: number) => props.columns[i]?.minWidth ?? FLEX_COL_MIN;
watch(
	() => props.columns,
	(cols) => {
		colWidths.value = Array.from(
			{ length: cols.length },
			(_, i) => colWidths.value[i] ?? cols[i]?.width ?? null
		);
	},
	{ immediate: true }
);

// Header and rows are one css grid spanning every column, so there's no flex seam.
// A flexible track is `minmax(min, min fr)`: it never drops below its `minWidth` and takes
// leftover space in proportion to it. A resized one is a fixed `${w}px`, so it stays put and can shrink.
const FIXED_COL = "2.5rem"; // checkbox / `#` / row menu — matches `w-10`
const cellsReadOnly = computed(() => props.disabled || props.rowClickEdits);
const canAddRows = computed(
	() => !props.disabled && !props.cannotAddRows && props.columns.length > 0
);
const templateColumns = computed(() => {
	const fields = colWidths.value.map((w, i) => {
		if (w != null) return `${w}px`;
		const min = flexMin(i);
		return `minmax(${min}px, ${min}fr)`;
	});
	const lead = props.disabled ? [FIXED_COL] : [FIXED_COL, FIXED_COL]; // (checkbox) + `#`
	return [...lead, ...fields, FIXED_COL].join(" "); // + row menu
});

// Floor the grid box at the sum of every track's minimum, so the row/header
// backgrounds span the full content when the columns overflow.
const gridMinWidth = computed(() => {
	const fixedCount = (props.disabled ? 1 : 2) + 1; // lead tracks + row menu
	const fieldPx = colWidths.value.reduce<number>((sum, w, i) => sum + (w ?? flexMin(i)), 0);
	return `calc(${fixedCount * 2.5}rem + ${fieldPx}px)`;
});

// Sticky offset for the `#` column: after the checkbox column when selection is on,
// else flush left. Inline style (not a `left-*` utility) so the JIT can't drop it.
const SIDE_COL_WIDTH = "2.5rem";
const numberColLeft = computed(() => (props.disabled ? "0" : SIDE_COL_WIDTH));

// Width of the frozen-left region the left shadow hugs: `#` alone, plus the
// checkbox column when selection is on. (The right shadow hugs the row menu column.)
const leftShadowOffset = computed(() => (props.disabled ? "2.5rem" : "5rem"));

// Show each side's shadow while there's content scrolled off that way, so it's clear
// the grid pans. The `ceil()` epsilon absorbs sub-pixel rounding at the far right.
const scroller = ref<HTMLElement | null>(null);
const canScrollLeft = ref(false);
const canScrollRight = ref(false);
function updateScrollShadows() {
	const el = scroller.value;
	if (!el) return;
	canScrollLeft.value = el.scrollLeft > 0;
	canScrollRight.value = Math.ceil(el.scrollLeft + el.clientWidth) < el.scrollWidth;
}

let resizeObserver: ResizeObserver | null = null;
onMounted(() => {
	updateScrollShadows();
	resizeObserver = new ResizeObserver(updateScrollShadows);
	if (scroller.value) resizeObserver.observe(scroller.value);
});
onBeforeUnmount(() => resizeObserver?.disconnect());

// scrollWidth changes after the DOM updates, so recompute on the next tick.
watch([templateColumns, () => rows.value.length], () => nextTick(updateScrollShadows));

// Drag-to-resize: seed `startWidth` from the cell's rendered px width so the first
// drag off a flexible column doesn't jump. Listeners on `window` so the drag
// survives the pointer leaving the thin handle.
const resizingIndex = ref<number | null>(null);
let startX = 0;
let startWidth = 0;

function startResize(index: number, e: MouseEvent) {
	const cell = (e.currentTarget as HTMLElement).parentElement;
	if (!cell) return;
	resizingIndex.value = index;
	startX = e.clientX;
	startWidth = cell.offsetWidth;
	window.addEventListener("mousemove", onResize);
	window.addEventListener("mouseup", stopResize);
	e.preventDefault(); // don't start a text selection during the drag
}

function onResize(e: MouseEvent) {
	if (resizingIndex.value == null) return;
	const next = Math.max(MIN_COL_WIDTH, startWidth + (e.clientX - startX));
	const widths = colWidths.value.slice();
	widths[resizingIndex.value] = next;
	colWidths.value = widths;
}

function stopResize() {
	resizingIndex.value = null;
	window.removeEventListener("mousemove", onResize);
	window.removeEventListener("mouseup", stopResize);
}

onBeforeUnmount(stopResize);

// One alignment drives both the header label and the cells. `text-align` is
// inherited, so it flows down to the embedded control's text and the plain fallback.
function alignClass(align: GridColumn["align"]): string {
	if (align === "right") return "text-right";
	if (align === "center") return "text-center";
	return "text-left";
}

// Identity by `name ?? __row_id`, so it survives a save: the saved response
// replaces every row object, which used to empty the selection. The WeakMap
// remains for rows that reached the grid with neither (`v-for`/Draggable need a
// key regardless).
let uid = 0;
const rowKeys = new WeakMap<object, string>();
function keyOf(row: Record<string, any>): string {
	const identified = rowKey(row);
	if (identified) return identified;
	let key = rowKeys.get(row);
	if (!key) {
		key = `r${uid++}`;
		rowKeys.set(row, key);
	}
	return key;
}

// Selection by stable key, so it tracks rows across reorder/delete/edit.
const selected = ref(new Set<string>());
const selectedCount = computed(() => {
	// `rows` is the source of truth — count only keys still present.
	let n = 0;
	for (const row of rows.value) if (selected.value.has(keyOf(row))) n++;
	return n;
});
const allSelected = computed(
	() => rows.value.length > 0 && rows.value.every((row) => selected.value.has(keyOf(row)))
);

const canDeleteSelected = computed(() => !props.cannotDeleteRows && selectedCount.value > 0);
const showActions = computed(
	() =>
		!props.disabled &&
		props.columns.length > 0 &&
		(!props.cannotAddRows || canDeleteSelected.value)
);

function isSelected(row: Record<string, any>): boolean {
	return selected.value.has(keyOf(row));
}
// Set membership from the emitted `checked`, NOT a blind toggle: frappe-ui's
// Checkbox emits `update:modelValue` twice per click, which would cancel a toggle.
// The idempotent set makes the double emit harmless (same for `toggleAll`).
function setRow(row: Record<string, any>, checked: boolean) {
	const key = keyOf(row);
	const next = new Set(selected.value);
	checked ? next.add(key) : next.delete(key);
	selected.value = next;
}
function toggleAll(checked: boolean) {
	selected.value = checked ? new Set(rows.value.map(keyOf)) : new Set();
}

// Live edits mutate the row IN PLACE: keeping array/row identities stable stops
// vuedraggable from reconciling the row DOM and stealing focus on each keystroke.
// The row is shared by reference with the parent, so the write is visible without a
// model reassignment. Structural ops below build a new array — no focused cell there.
function updateCell(index: number, col: T, value: any) {
	rows.value[index][col.fieldname] = value;
}

function commitCell(index: number, col: T, value: any) {
	const row = rows.value[index];
	row[col.fieldname] = value;
	emit("commit", { row, column: col });
	emit("change", rows.value);
}

function addRow() {
	insertRow(rows.value.length);
}

// `newRow` seeds the child doctype's docfield defaults; the caller supplies it
// because the grid sees only the columns, not the whole child form.
function freshRow(): Record<string, any> {
	return identify(props.newRow?.() ?? {});
}

function insertRow(index: number, row = freshRow()): boolean {
	if (!canAddRows.value) return false;
	const next = [...rows.value];
	next.splice(index, 0, row);
	rows.value = next;
	emit("add", { row });
	emit("change", next);
	return true;
}

// Without `canAddRows` only Edit is left, as v1's row form drops its insert buttons.
function rowMenu(row: Record<string, any>, index: number): ActionMenuItem[] {
	const edit = {
		label: __("Edit"),
		icon: "lucide-square-pen",
		onClick: () => emit("edit", { row, index }),
	};
	if (!canAddRows.value) return [edit];
	return [
		edit,
		{
			label: __("Insert Above"),
			icon: "lucide-arrow-up",
			shortcut: rowShortcutHint("Mod+ArrowUp"),
			onClick: () => runRowAction("insertAbove", index),
		},
		{
			label: __("Insert Below"),
			icon: "lucide-arrow-down",
			shortcut: rowShortcutHint("Mod+ArrowDown"),
			onClick: () => runRowAction("insertBelow", index),
		},
		{
			label: __("Duplicate"),
			icon: "lucide-copy",
			shortcut: rowShortcutHint("Shift+Alt+ArrowDown"),
			onClick: () => runRowAction("duplicate", index),
		},
	];
}

// The row keys work only while cells take typing (see onCellKeydown).
function rowShortcutHint(combo: string) {
	return cellsReadOnly.value ? undefined : combo;
}

function rowMenuOptions(row: Record<string, any>, index: number) {
	return menuOptions([{ items: rowMenu(row, index) }]);
}

// One context menu serves every row; the row under the pointer sets its items
// before reka's trigger, on the wrapper, opens it.
const contextRowIndex = ref<number | null>(null);
const contextMenu = computed(() => {
	const index = contextRowIndex.value;
	const row = index == null ? undefined : rows.value[index];
	return row ? rowMenuOptions(row, index!) : [];
});

// Capture phase: an arrow must move cells before a closed picker opens on it.
function onCellKeydown(e: KeyboardEvent) {
	const at = cellsReadOnly.value ? null : cellAt(e.target);
	if (!at) return;
	const shortcut = rowShortcut(e);
	const step = shortcut ? null : arrowStep(e);
	if (shortcut) {
		if (!runRowShortcut(shortcut, at)) return;
	} else if (!step || !moveFocus(scroller.value!, at, step)) return;
	e.preventDefault();
	e.stopPropagation();
}

function runRowShortcut(shortcut: RowAction, at: CellAt): boolean {
	const index = runRowAction(shortcut, at.rowIndex);
	if (index == null) return false;
	nextTick(() => focusCell(scroller.value!, { rowIndex: index, columnIndex: at.columnIndex }));
	return true;
}

/** Inserts a fresh row or a copy beside `rowIndex`; returns the new row's index. */
function runRowAction(action: RowAction, rowIndex: number): number | null {
	if (!canAddRows.value) return null;
	const index = action === "insertAbove" ? rowIndex : rowIndex + 1;
	const row = action === "duplicate" ? copyRow(rows.value[rowIndex]) : freshRow();
	return insertRow(index, row) ? index : null;
}

function onCellPaste(e: ClipboardEvent) {
	const at = cellsReadOnly.value ? null : cellAt(e.target);
	if (!at || !acceptsPaste(e.target)) return;
	const block = parseBlock(e.clipboardData?.getData("text/plain") ?? "");
	if (!isBlock(block)) return;
	e.preventDefault();
	// A focused control keeps its own draft and would commit it back on blur.
	(e.target as HTMLElement).blur();
	const target = { ...at, rowCount: rows.value.length, columns: props.columns };
	applyPaste(planPaste(block, { ...target, canAddRows: canAddRows.value }));
	nextTick(() => focusCell(scroller.value!, at));
}

// Rows are added first, so a cell commits on a row its consumer already knows.
function applyPaste({ addRows, writes }: PastePlan) {
	const added = Array.from({ length: addRows }, freshRow);
	const next = [...rows.value, ...added];
	if (added.length) {
		rows.value = next;
		for (const row of added) emit("add", { row });
	}
	// Every write and the `change` land before any commit, whose handlers may reshape the rows.
	const written: { row: Record<string, any>; column: T }[] = [];
	for (const { rowIndex, columnIndex, text } of writes) {
		const row = next[rowIndex];
		const column = props.columns[columnIndex];
		const parsed = props.parsePaste ? props.parsePaste(row, column, text) : { value: text };
		if (!parsed || row[column.fieldname] === parsed.value) continue;
		row[column.fieldname] = parsed.value;
		written.push({ row, column });
	}
	if (added.length || written.length) emit("change", next);
	for (const { row, column } of written) emit("commit", { row, column, pasted: true });
}

function deleteSelected() {
	const isRemoved = (row: Record<string, any>) => selected.value.has(keyOf(row));
	const removed = rows.value.filter(isRemoved);
	const next = rows.value.filter((row) => !isRemoved(row));
	rows.value = next;
	selected.value = new Set();
	emit("remove", { rows: removed });
	emit("change", next);
}

// Draggable hands back the reordered array (same row objects, so keys/selection
// survive). Forward it through the model and `change`.
function reorder(next: Record<string, any>[]) {
	rows.value = next;
	emit("change", next);
}

function cellErrorLines(row: Record<string, any>, column: T): string[] {
	return [props.cellError?.(row, column) ?? []].flat().filter(Boolean);
}

// Where cells only read, a row click opens the dialog (a cell's content is inert,
// so the click reaches the row). Editable grids keep inline editing — only the row
// menu's Edit opens the dialog there.
function onRowClick(row: Record<string, any>, index: number) {
	if (cellsReadOnly.value) emit("edit", { row, index });
}
</script>

<style scoped>
/* Strip each control's chrome (border, radius, background, shadow) so a row reads
 * as a flat table, not a stack of bordered inputs.
 * `[data-slot="trigger"]` is frappe-ui's stable hook for the Combobox/Select/
 * Autocomplete/MultiSelect trigger (a `div`, not a `button`), so it needs targeting.
 * An Attach Image thumbnail is a HoverCard trigger too, and keeps its own size,
 * as does a Color swatch. */
.grid-cell :deep(input:not([type="checkbox"])),
.grid-cell :deep(textarea),
.grid-cell :deep(select),
.grid-cell
	:deep(button:not([data-slot="clear"]):not([data-slot="edit"]):not([data-slot="swatch"])),
.grid-cell :deep(.combobox),
.grid-cell :deep([data-slot="trigger"]:not(img)),
.grid-cell :deep([data-slot="link-value"]),
.grid-cell :deep([data-slot="read-value"]) {
	border: none;
	border-radius: 0;
	background-color: var(--surface-base);
	box-shadow: none;
	min-height: 34px;
}

/* Text-like controls (and the trigger) fill the cell; compact controls
 * (checkbox/rating buttons) keep their natural size so they aren't stretched. */
.grid-cell :deep(input:not([type="checkbox"])),
.grid-cell :deep(textarea),
.grid-cell :deep(select),
.grid-cell :deep([data-slot="trigger"]:not(img)) {
	width: 100%;
}

/* The trigger is `inline-flex` by default — make it stretch to the cell width. */
.grid-cell :deep([data-slot="trigger"]:not(img)) {
	display: flex;
}

/* Controls reset their own `text-align`, so the value text needs an explicit rule
 * to follow the column's alignment. */
.grid-cell.text-right :deep(input:not([type="checkbox"])),
.grid-cell.text-right :deep(textarea) {
	text-align: right;
}

.grid-cell :deep([data-slot="read-value"]) {
	width: 100%;
}

.grid-cell :deep([data-slot="read-value"] > span) {
	overflow: hidden;
	text-overflow: ellipsis;
	white-space: nowrap;
}

.grid-cell.text-right :deep([data-slot="read-value"]) {
	justify-content: flex-end;
}

.grid-cell.text-center :deep(input:not([type="checkbox"])),
.grid-cell.text-center :deep(textarea) {
	text-align: center;
}

/* Single-row textarea inside the grid (the dialog form keeps the full height).
 * No vertical padding: a textarea scrolls into its padding, so the next line would peek. */
.grid-cell :deep(textarea) {
	height: 34px;
	min-height: 34px;
	padding-block: 0;
	line-height: 34px;
	resize: none;
}

/* Kill the rubber-band when panning the grid. X axis only, else it would also
 * swallow vertical wheel scrolling and lock the page. Set directly so the JIT keeps it. */
.grid-scroller {
	overscroll-behavior-x: none;
}

/* One continuous gradient strip per side (vs. per-cell box-shadows, which seam at
 * row borders). Above the cells but `pointer-events: none`; fades via `is-visible`. */
.grid-scroll-shadow {
	position: absolute;
	top: 0;
	bottom: 0;
	width: 16px;
	z-index: 20;
	pointer-events: none;
	opacity: 0;
	transition: opacity 0.15s ease;
}

.grid-scroll-shadow.is-visible {
	opacity: 1;
}

.grid-scroll-shadow-left {
	background: linear-gradient(to right, rgb(0 0 0 / 0.05), transparent);
}

.grid-scroll-shadow-right {
	background: linear-gradient(to left, rgb(0 0 0 / 0.05), transparent);
}

/* Resize handle: thin hit-area on the header cell's right edge; the line shows on
 * hover/drag to signal the grab target. */
.grid-col-resize {
	position: absolute;
	top: 0;
	right: 0;
	bottom: 0;
	width: 7px;
	z-index: 3;
	cursor: col-resize;
	user-select: none;
}

.grid-col-resize::after {
	content: "";
	position: absolute;
	top: 0;
	right: 0;
	bottom: 0;
	width: 2px;
	background-color: var(--outline-gray-3);
	opacity: 0;
}

.grid-col-resize:hover::after,
.grid-col-resize.is-resizing::after {
	opacity: 1;
}

/* The cell is the focus ring for its control. Drawn as an overlay pseudo-element,
 * not an inset shadow, which the control's own background would paint over. */
.grid-cell {
	position: relative;
}

.grid-cell:focus-within::after {
	content: "";
	position: absolute;
	inset: 0;
	z-index: 2;
	pointer-events: none;
	box-shadow: inset 0 0 0 1px var(--outline-gray-3);
}

/* An error keeps its red ring while the cell is focused. */
.grid-cell[data-invalid]::after,
.grid-cell[data-invalid]:focus-within::after {
	content: "";
	position: absolute;
	inset: 0;
	z-index: 2;
	pointer-events: none;
	box-shadow: inset 0 0 0 1px var(--outline-red-5);
}

/* Suppress only the primary control's own ring so it doesn't double up with the
 * cell ring. Sub-controls (e.g. Link's clear/redirect/edit) keep their native ring. */
.grid-cell :deep(input:not([type="checkbox"]):focus),
.grid-cell :deep(textarea:focus),
.grid-cell :deep(select:focus),
.grid-cell :deep([data-slot="trigger"]:focus),
.grid-cell :deep([data-slot="trigger"]:focus-within),
.grid-cell :deep([data-slot="trigger"][data-state="open"]) {
	box-shadow: none !important;
	outline: none !important;
}

/* Read-only cells: a cell's content is inert, so a click reaches the row and the cell keeps
 * its hover. A read-only Link's record link and edit button come back. */
.grid-read-cells :deep(.grid-cell > *) {
	pointer-events: none;
}

.grid-read-cells .grid-cell :deep([data-slot="link-value"] a),
.grid-read-cells .grid-cell :deep([data-slot="edit"]) {
	pointer-events: auto;
}

.grid-read-cells .grid-row:hover :deep([data-slot="edit"]) {
	display: grid;
}
</style>
