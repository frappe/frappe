<!-- `TableMultiSelect` on a phone: the same props, slots and exposed methods, drawn as chips in a
     box that opens a BottomSheet. Each tap in the sheet adds or removes a value; the field takes
     them all when the sheet closes, so a panel row stays open while they are picked. A field picks
     this or `TableMultiSelect` by width. -->
<template>
	<PickerTrigger
		ref="trigger"
		v-model:open="open"
		:text="null"
		:placeholder="placeholder"
		:label="label"
		:description="description"
		:required="required"
		:error="error"
		:disabled="disabled"
		:panel="panel"
	>
		<template v-if="$slots.description" #description><slot name="description" /></template>
		<SelectedChip
			v-for="value in model"
			:key="value"
			:label="labelOf(value)"
			:panel="panel"
			:removable="disabled ? undefined : true"
			@remove="model = model.filter((one) => one !== value)"
		/>
		<span v-if="!model.length" class="truncate text-ink-gray-4">
			{{ placeholder ?? __("Select") }}
		</span>
		<template #sheet="{ rowLabel, dismiss }">
			<PickerSheet
				v-model:open="open"
				v-model:query="query"
				:title="label || rowLabel || placeholder || __(doctype)"
				:sections="[{ options }]"
				:picked="picked"
				searchable
				multiple
				:loading="search.loading.value"
				:creatable="creatable"
				:clearable="!!picked.length"
				@pick="toggle"
				@create="create"
				@clear="picked = []"
				@dismiss="finish(dismiss)"
			>
				<template #create="{ query: typed }">
					<slot name="create" :query="typed">
						{{ typed ? __('Create "{0}"', [typed]) : __("Create") }}
					</slot>
				</template>
			</PickerSheet>
		</template>
	</PickerTrigger>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, ref, useTemplateRef, watch } from "vue";
import { debounce } from "frappe-ui";
import { useLinkSearch } from "../../composables/useLinkSearch";
import { translate as __ } from "../../utils/translate";
import PickerSheet from "../PickerSheet/PickerSheet.vue";
import PickerTrigger from "../PickerSheet/PickerTrigger.vue";
import SelectedChip from "./SelectedChip.vue";
import { pickedOptions } from "./pickedOptions";
import type {
	TableMultiSelectEmits,
	TableMultiSelectExposed,
	TableMultiSelectProps,
	TableMultiSelectSlots,
} from "./types";

const props = withDefaults(defineProps<TableMultiSelectProps>(), {
	filters: () => ({}),
	disabled: false,
	creatable: false,
});

const emit = defineEmits<TableMultiSelectEmits>();
defineSlots<TableMultiSelectSlots>();

const model = defineModel<string[]>({ default: () => [] });
const open = defineModel<boolean>("open", { default: false });
const query = ref("");
const trigger = useTemplateRef<{ focus: () => void }>("trigger");

const search = useLinkSearch(
	() => props.doctype,
	() => props.filters
);

// The values picked in the open sheet; the field takes them when it closes.
const picked = ref<string[]>([]);

const options = computed(() => pickedOptions(search.data.value ?? [], picked.value, props.titles));

function labelOf(value: string) {
	const found = search.data.value?.find((option) => option.value === value);
	return props.titles?.[value] ?? found?.label ?? value;
}

function toggle(value: string) {
	picked.value = picked.value.includes(value)
		? picked.value.filter((one) => one !== value)
		: [...picked.value, value];
}

const changed = () => picked.value.join("\n") !== model.value.join("\n");

/** Hands the picks to the field, or, with none changed, lets the box close a panel row. */
function finish(dismiss: () => void) {
	if (changed()) model.value = picked.value;
	else dismiss();
}

// The picks so far go to the field first; the host's Create then adds the new record.
function create(typed: string) {
	if (changed()) model.value = picked.value;
	emit("create", typed);
}

// The text last asked for: an open resets the typed text, which must not ask for "" twice.
let asked: string | null = null;

function load(text = "", fresh = false) {
	asked = text;
	void search.search(text, { fresh });
}

const searchFor = debounce((text: string) => text !== asked && load(text), 300);

watch(open, (isOpen) => {
	if (!isOpen) return searchFor.cancel();
	picked.value = [...model.value];
	load("");
});
// As `TableMultiSelect` does: the chips' labels come from the first answer.
watch([() => props.doctype, () => props.filters], () => load(""), { immediate: true, deep: true });
watch(query, (text) => open.value && searchFor(text.trim()));

onBeforeUnmount(() => searchFor.cancel());

defineExpose<TableMultiSelectExposed>({
	search: (text, { fresh = false } = {}) => load(text, fresh),
	focus: () => trigger.value?.focus(),
});
</script>
