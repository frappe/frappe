<!--
  ColumnSettings — a controlled, meta-driven list-view control. Its `v-model` is
  an ordered list of Columns (`{ fieldname, label, width? }[]`): presence means
  shown, array order is display order, and `width` is the slice a column resize
  co-writes (the host wires that sync via `useListView`, see ADR-0006). The
  control owns no data resource and never persists — changes go live into the
  model with no apply button; reset / reset-to-defaults are host concerns.

  Field Options come from the doctype's Meta (`useDoctypeMeta` → `getColumnOptions`),
  not a CRM endpoint. `align`/`type`/`options` are derived from Meta at serialize
  time (`serializeColumns`), never stored on a Column.

  The popover is a switch list in frappe-ui Combobox's geometry: a plain search
  line, then "Shown" (table order, rename, drag) and "Hidden" (A–Z). Every label,
  group title and the search text start on one 12px lane, so the drag handle sits
  on the right beside the switch. Drag-reorder uses `vuedraggable`.
-->
<template>
	<Popover ref="popoverRef" side="bottom" align="end">
		<template #trigger>
			<Button
				:label="hideLabel ? undefined : 'Columns'"
				:icon="hideLabel ? 'lucide-columns-3' : undefined"
				:iconLeft="!hideLabel ? 'lucide-columns-3' : undefined"
				aria-label="Columns"
				@click="reopen"
			/>
		</template>
		<template #default>
			<div class="flex w-80 flex-col">
				<!-- The Combobox search line: no fill, a divider under it. -->
				<div class="flex items-center gap-2 border-b border-outline-gray-1 px-3">
					<input
						v-model="query"
						class="min-w-0 flex-1 border-0 bg-transparent px-0 py-2 text-base text-ink-gray-8 outline-none placeholder:text-ink-gray-4 focus:ring-0"
						:placeholder="__('Search fields')"
						:aria-label="__('Search fields')"
					/>
				</div>
				<div class="flex max-h-[360px] flex-col overflow-y-auto p-1">
					<div :class="groupTitleClasses">{{ __("Shown") }}</div>
					<!-- The whole model rides the draggable, so a reorder never drops the
					     columns a search hides; rows that miss the search use v-show. -->
					<Draggable
						:modelValue="model"
						:item-key="(c: Column) => c.fieldname"
						:disabled="isSearching || editIndex !== null"
						handle=".column-drag-handle"
						tag="div"
						@update:modelValue="reorder"
					>
						<template #item="{ element: column, index: i }">
							<div
								v-show="matches(column.label)"
								:class="[rowClasses, 'group']"
								data-slot="shown-column"
							>
								<!-- Rename writes a local `draft`, so Esc reverts and typing doesn't
								     churn the list; Enter or blur commits. -->
								<TextInput
									v-if="editIndex === i"
									:ref="focusInput"
									size="sm"
									class="-ms-2 min-w-0 flex-1"
									:modelValue="draft"
									:aria-label="__('Column label')"
									@update:modelValue="(value: string) => (draft = value)"
									@keydown.enter.prevent="commitEdit"
									@keydown.esc.stop.prevent="cancelEdit"
									@blur="commitEdit"
								/>
								<span
									v-else
									class="min-w-0 flex-1 truncate leading-tighter"
									@dblclick="editColumn(i)"
								>
									{{ column.label }}
								</span>
								<Button
									v-if="editIndex !== i"
									:class="hoverOnlyClasses"
									variant="ghost"
									icon="lucide-pencil"
									:aria-label="__('Rename {0}', [column.label])"
									@click="editColumn(i)"
								/>
								<span
									v-if="!isSearching"
									:class="[
										hoverOnlyClasses,
										'column-drag-handle lucide-grip-vertical size-4 shrink-0 cursor-grab text-ink-gray-4',
									]"
									:aria-label="__('Drag to reorder')"
									role="img"
								/>
								<Switch
									:modelValue="true"
									:aria-label="__('Hide {0}', [column.label])"
									@update:modelValue="removeColumn(i)"
								/>
							</div>
						</template>
					</Draggable>
					<div v-if="!shownMatches.length" :class="emptyClasses">
						{{ isSearching ? __("No shown column matches") : __("No column shown") }}
					</div>
					<div :class="[groupTitleClasses, 'mt-1.5']">{{ __("Hidden") }}</div>
					<div
						v-for="option in hiddenMatches"
						:key="option.fieldname"
						:class="rowClasses"
						data-slot="hidden-column"
					>
						<span class="min-w-0 flex-1 truncate leading-tighter">{{
							option.label
						}}</span>
						<Switch
							:modelValue="false"
							:aria-label="__('Show {0}', [option.label])"
							@update:modelValue="addColumn(option)"
						/>
					</div>
					<div v-if="!hiddenMatches.length" :class="emptyClasses">
						{{
							isSearching
								? __("No hidden field matches")
								: __("Every field is shown")
						}}
					</div>
				</div>
				<!-- Reset to the Meta defaults. The host owns the defaults (ADR-0006), so
				     this only emits; `canReset` hides it when nothing to undo. The first
				     click arms an inline confirm, the second emits. -->
				<div v-if="canReset" class="flex justify-end border-t border-outline-gray-1 p-1">
					<Button
						:class="confirmingReset ? undefined : '!text-ink-gray-5'"
						:variant="confirmingReset ? 'subtle' : 'ghost'"
						:theme="confirmingReset ? 'red' : 'gray'"
						iconLeft="lucide-rotate-ccw"
						:label="confirmingReset ? __('Confirm reset') : __('Reset to default')"
						@click="onResetClick"
					/>
				</div>
			</div>
		</template>
	</Popover>
</template>

<script setup lang="ts">
import { computed, nextTick, ref } from "vue";
import { Button, Popover, Switch, TextInput } from "frappe-ui";
// @ts-ignore — vuedraggable ships no bundled types
import Draggable from "vuedraggable";
import { useDoctypeMeta } from "../../composables/useDoctypeMeta";
import { translate as __ } from "../../utils/translate";
import { getColumnOptions } from "./getColumnOptions";
import type { Column, ColumnOption, ColumnSettingsProps } from "./types";

const props = withDefaults(defineProps<ColumnSettingsProps>(), {
	hideLabel: false,
	canReset: false,
	synthetic: () => [],
});

// Reset is the host's job (ADR-0006): the controlled popover holds no defaults, so
// it only signals intent and the host restores them.
const emit = defineEmits<{ reset: [] }>();

// Combobox geometry: group titles and rows pad 8px inside the list's 4px, so their
// text starts on the search line's 12px lane.
const groupTitleClasses = "flex h-7 items-center px-2 text-sm-medium text-ink-gray-4";
const rowClasses =
	"flex min-h-8 items-center gap-2 rounded px-2 text-base text-ink-gray-8 hover:bg-surface-gray-2";
const emptyClasses = "px-2 py-1.5 text-base text-ink-gray-5";
const hoverOnlyClasses =
	"shrink-0 opacity-0 transition-opacity group-hover:opacity-100 focus-visible:opacity-100";

// Reset discards every customization (columns shown, order, labels, widths), so
// it confirms inline: the first click arms the button (red "Confirm reset"), the
// second emits. Re-opening the popover disarms it.
const confirmingReset = ref(false);

function onResetClick() {
	if (confirmingReset.value) {
		emit("reset");
		confirmingReset.value = false;
	} else {
		confirmingReset.value = true;
	}
}

// `v-model` is the ordered list of Columns. The component is controlled: it only
// reads and re-emits this array, never a data resource and never persistence.
const model = defineModel<Column[]>({ default: () => [] });

const popoverRef = ref<{ open: () => void } | null>(null);
const query = ref("");

// Each opening starts with no search and the reset disarmed.
function reopen() {
	confirmingReset.value = false;
	query.value = "";
}

/** Opens the columns popover, as the button does. */
function open() {
	reopen();
	popoverRef.value?.open();
}

defineExpose({ open });

const { meta } = useDoctypeMeta(props.doctype);

// Field Options derived client-side from Meta, unioned with the host's synthetic
// columns (ADR-0033) — no CRM endpoint.
const allOptions = computed<ColumnOption[]>(() =>
	getColumnOptions(meta.value?.fields ?? [], props.synthetic)
);

const isSearching = computed(() => query.value.trim() !== "");

function matches(label: string): boolean {
	return label.toLowerCase().includes(query.value.trim().toLowerCase());
}

const shownMatches = computed(() => model.value.filter((c) => matches(c.label)));

// Every column not shown, A–Z.
const hiddenMatches = computed<ColumnOption[]>(() => {
	const shown = new Set(model.value.map((c) => c.fieldname));
	return allOptions.value
		.filter((o) => !shown.has(o.fieldname) && matches(o.label))
		.sort((a, b) => a.label.localeCompare(b.label));
});

function addColumn(option: ColumnOption) {
	if (model.value.some((c) => c.fieldname === option.fieldname)) return;
	model.value = [...model.value, { fieldname: option.fieldname, label: option.label }];
}

function removeColumn(index: number) {
	model.value = model.value.filter((_, i) => i !== index);
}

function reorder(next: Column[]) {
	model.value = next;
}

// Inline rename holds a component-local draft so Esc discards the edit without
// touching the model; only commit writes it back. Width is never edited here —
// drag-resize in the table owns it (ADR-0006). An empty/whitespace label is
// rejected so a column never loses its header.
const editIndex = ref<number | null>(null);
const draft = ref("");

function editColumn(index: number) {
	if (editIndex.value === index) return;
	draft.value = model.value[index].label;
	editIndex.value = index;
}

// Focus and select the rename input once when it mounts, so typing replaces the
// current label. A function ref runs on every patch, hence the guard. TextInput
// exposes its native input as `inputElement` (`el` before frappe-ui 1.3).
let focusedInput: HTMLInputElement | null = null;

function focusInput(component: unknown) {
	const exposed = component as { inputElement?: unknown; el?: unknown } | null;
	const el = exposed?.inputElement ?? exposed?.el;
	if (!(el instanceof HTMLInputElement) || el === focusedInput) return;
	focusedInput = el;
	nextTick(() => {
		el.focus();
		el.select();
	});
}

function cancelEdit() {
	editIndex.value = null;
}

// Enter and blur both commit; whichever fires first clears editIndex, so the
// other becomes a no-op.
function commitEdit() {
	const index = editIndex.value;
	if (index === null) return;
	const label = draft.value.trim();
	editIndex.value = null;
	if (!label || label === model.value[index].label) return;
	model.value = model.value.map((c, i) => (i === index ? { ...c, label } : c));
}
</script>
