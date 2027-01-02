<!--
  SortBy — a controlled, meta-driven list-view control. Its `v-model` is a list of
  Sorts (`{ fieldname, direction }[]`); it owns no data resource and never touches
  CRM's Views concept. The host serializes the array to a Frappe `order_by` string
  (via the exported `serializeOrderBy`) and refetches.

  Field Options come from the doctype's Meta (`useDoctypeMeta` → `getSortOptions`),
  not a CRM endpoint. The empty state is purely literal: an empty array renders the
  plain "Sort" button — any "default = unsorted" rule belongs to the host.

  The popover reads as a sentence per sort: "Sort by <field> <direction>", then
  "then by …". Rows sit on one grid (each row a subgrid) so the field and direction
  columns line up. A row's field is a Link-style input (`SortField`, frappe-ui's
  `Combobox` in input mode); the empty state's picker is the Combobox in button mode.
  The direction words come from the field type (`sortDirections.ts`); drag-reorder
  uses `vuedraggable`.
-->
<template>
	<!-- Empty: a plain "Sort" button that opens the field picker; picking a field
	     sorts by it and opens the sort popover. -->
	<Combobox
		v-if="!model.length"
		v-model:open="pickingFirst"
		:options="addableOptions"
		:modelValue="null"
		:placeholder="__('Search fields')"
		@update:selectedOption="addSort"
	>
		<template #trigger>
			<Button
				:label="hideLabel ? undefined : 'Sort'"
				:icon="hideLabel ? 'lucide-arrow-up-down' : undefined"
				:iconLeft="!hideLabel ? 'lucide-arrow-up-down' : undefined"
				aria-label="Sort"
			/>
		</template>
	</Combobox>

	<!-- Non-empty: the sort popover (single-sort compact / multi-sort badge). A pointer
	     open leaves focus alone, so the first field input is not selected; a keyboard
	     open moves focus into the popover. -->
	<Popover v-else ref="popoverRef" side="bottom" align="end" :autoFocus="!openedByPointer">
		<template #trigger="{ open }">
			<!-- One root across sort counts: a swapped root strands the popover at 0,0. -->
			<div
				class="flex items-center justify-center"
				@pointerdown="openedByPointer = true"
				@keydown="openedByPointer = false"
			>
				<Button
					v-if="model.length > 1"
					:label="'Sort'"
					:icon="hideLabel ? 'lucide-arrow-up-down' : undefined"
					:iconLeft="!hideLabel ? 'lucide-arrow-up-down' : undefined"
				>
					<template #suffix>
						<div
							class="flex h-5 w-5 items-center justify-center rounded-[5px] bg-surface-base pt-px text-xs-medium text-ink-gray-8 shadow-sm"
						>
							{{ model.length }}
						</div>
					</template>
				</Button>
				<template v-else>
					<Button
						class="relative rounded-r-none border-r focus-visible:z-10"
						:icon="directionIcon(model[0].direction)"
						:aria-label="model[0].direction === 'asc' ? 'Ascending' : 'Descending'"
						@click.stop="toggleDirection(0)"
					/>
					<Button
						:label="labelFor(model[0].fieldname)"
						class="relative shrink-0 rounded-l-none [&_svg]:text-ink-gray-5 focus-visible:z-10"
						:iconRight="open ? 'lucide-chevron-up' : 'lucide-chevron-down'"
					/>
				</template>
			</div>
		</template>
		<template #default="{ close }">
			<div class="flex flex-col gap-1 p-2">
				<Draggable
					:class="[
						'grid items-center gap-x-2 gap-y-1 px-1 py-0.5',
						canReorder
							? 'grid-cols-[minmax(52px,max-content)_max-content_max-content_auto_auto]'
							: 'grid-cols-[minmax(52px,max-content)_max-content_max-content_auto]',
					]"
					:modelValue="model"
					:item-key="(s: Sort) => s.fieldname"
					handle=".sort-drag-handle"
					tag="div"
					@update:modelValue="reorder"
				>
					<template #item="{ element: sort, index: i }">
						<div
							class="group col-span-full grid grid-cols-subgrid items-center"
							data-slot="sort-row"
						>
							<span class="text-base text-ink-gray-5">
								{{ i ? __("then by") : __("Sort by") }}
							</span>
							<SortField
								:modelValue="sort.fieldname"
								:options="optionsFor(sort.fieldname)"
								:label="labelFor(sort.fieldname)"
								@pick="(o: unknown) => changeField(o, i)"
							/>
							<Select
								:modelValue="sort.direction"
								:options="directionOptions(sort.fieldname)"
								:aria-label="__('Direction')"
								@update:modelValue="(d: string) => setDirection(i, d)"
							/>
							<span
								v-if="canReorder"
								class="sort-drag-handle lucide-grip-vertical size-4 cursor-grab text-ink-gray-4 opacity-0 transition-opacity group-hover:opacity-100"
								:aria-label="__('Drag to reorder')"
								role="img"
							/>
							<Button
								variant="ghost"
								class="!text-ink-gray-5"
								icon="lucide-x"
								aria-label="Remove sort"
								@click="removeSort(i)"
							/>
						</div>
					</template>
					<!-- A new sort's row, its field focused with the list open; it joins the
					     model once a field is picked and goes away if the list closes first. -->
					<template v-if="adding" #footer>
						<div
							class="col-span-full grid grid-cols-subgrid items-center"
							data-slot="new-sort-row"
						>
							<span class="text-base text-ink-gray-5">{{ __("then by") }}</span>
							<SortField
								ref="newField"
								v-model:open="newFieldOpen"
								:modelValue="null"
								:options="addableOptions"
								:placeholder="__('Pick a field')"
								@pick="addSort"
								@update:open="(isOpen: boolean) => !isOpen && (adding = false)"
							/>
						</div>
					</template>
				</Draggable>
				<div class="flex items-center justify-between gap-2">
					<Button
						class="!text-ink-gray-5"
						variant="ghost"
						:label="__('Add another sort')"
						iconLeft="lucide-plus"
						@click="startAdding"
					/>
					<Button
						class="!text-ink-gray-5"
						variant="ghost"
						:label="__('Reset')"
						@click="clearSort(close)"
					/>
				</div>
			</div>
		</template>
	</Popover>
</template>

<script setup lang="ts">
import { computed, nextTick, ref } from "vue";
import { Button, Combobox, Popover, Select } from "frappe-ui";
// @ts-ignore — vuedraggable ships no bundled types
import Draggable from "vuedraggable";
import { useDoctypeMeta } from "../../composables/useDoctypeMeta";
import { translate as __ } from "../../utils/translate";
import { getSortOptions } from "./getSortOptions";
import SortField from "./SortField.vue";
import { getDefaultDirection, getDirectionOptions, getSortKind } from "./sortDirections";
import type { Sort, SortByProps, SortOption } from "./types";

const props = withDefaults(defineProps<SortByProps>(), {
	hideLabel: false,
});

// `v-model` is the ordered list of Sorts. The component is controlled: it only
// reads and re-emits this array, never a data resource.
const model = defineModel<Sort[]>({ default: () => [] });

const popoverRef = ref<{ open: () => void } | null>(null);
// The empty state's field picker, open from `open()` as from its button.
const pickingFirst = ref(false);

const openedByPointer = ref(false);

/** Opens the sort popover, or the field picker while nothing is sorted, as the button does. */
function open() {
	openedByPointer.value = false;
	if (model.value.length) popoverRef.value?.open();
	else pickingFirst.value = true;
}

defineExpose({ open });

const { meta } = useDoctypeMeta(props.doctype);

// Field Options derived client-side from Meta — no CRM endpoint.
const allOptions = computed<SortOption[]>(() => getSortOptions(meta.value?.fields ?? []));

const fieldtypes = computed(
	() => new Map((meta.value?.fields ?? []).map((f) => [f.fieldname, f.fieldtype]))
);

// Options offered by the "add" pickers: every sortable field not already chosen.
const addableOptions = computed<SortOption[]>(() => {
	const chosen = new Set(model.value.map((s) => s.fieldname));
	return allOptions.value.filter((o) => !chosen.has(o.fieldname));
});

const canReorder = computed(() => model.value.length > 1);

// For an in-list row's picker: addable fields plus the row's own current field,
// so the selected value stays selectable.
function optionsFor(fieldname: string): SortOption[] {
	const own = allOptions.value.find((o) => o.fieldname === fieldname);
	return own ? [own, ...addableOptions.value] : addableOptions.value;
}

function labelFor(fieldname: string): string {
	return allOptions.value.find((o) => o.fieldname === fieldname)?.label ?? fieldname;
}

function kindOf(fieldname: string) {
	return getSortKind(fieldname, fieldtypes.value.get(fieldname));
}

function directionOptions(fieldname: string) {
	return getDirectionOptions(kindOf(fieldname)).map((o) => ({ ...o, label: __(o.label) }));
}

function directionIcon(direction: Sort["direction"]): string {
	return direction === "asc" ? "lucide-arrow-up-z-a" : "lucide-arrow-down-a-z";
}

// Combobox's `update:selectedOption` hands back the chosen option (or null on
// clear); its `value` is the fieldname. Strings are tolerated defensively.
function fieldnameOf(option: unknown): string | null {
	if (!option) return null;
	if (typeof option === "string") return option;
	const o = option as { value?: string; fieldname?: string };
	return o.value ?? o.fieldname ?? null;
}

// "Add another sort" adds a row whose field is focused with its list open.
const adding = ref(false);
const newFieldOpen = ref(false);
const newField = ref<{ focus: () => void } | null>(null);

function startAdding() {
	adding.value = true;
	nextTick(() => {
		newField.value?.focus();
		newFieldOpen.value = true;
	});
}

function addSort(option: unknown) {
	adding.value = false;
	const fieldname = fieldnameOf(option);
	if (!fieldname || model.value.some((s) => s.fieldname === fieldname)) return;
	const wasEmpty = !model.value.length;
	model.value = [
		...model.value,
		{ fieldname, direction: getDefaultDirection(kindOf(fieldname)) },
	];
	// The first sort hands over to the popover, so its direction is one click away.
	if (wasEmpty) nextTick(() => popoverRef.value?.open());
}

// A new field brings its own default direction: the old one's words may not apply.
function changeField(option: unknown, index: number) {
	const fieldname = fieldnameOf(option);
	if (!fieldname || fieldname === model.value[index].fieldname) return;
	const direction = getDefaultDirection(kindOf(fieldname));
	model.value = model.value.map((s, i) => (i === index ? { fieldname, direction } : s));
}

function setDirection(index: number, direction: string) {
	if (direction !== "asc" && direction !== "desc") return;
	model.value = model.value.map((s, i) => (i === index ? { ...s, direction } : s));
}

function toggleDirection(index: number) {
	const direction = model.value[index].direction === "asc" ? "desc" : "asc";
	setDirection(index, direction);
}

function removeSort(index: number) {
	model.value = model.value.filter((_, i) => i !== index);
}

function reorder(next: Sort[]) {
	model.value = next;
}

function clearSort(close: () => void) {
	model.value = [];
	close();
}
</script>
