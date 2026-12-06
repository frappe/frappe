<!-- `TableMultiSelect` on a phone: the same props, slots and exposed methods, drawn as chips in a
     box that opens a BottomSheet. Each tap in the sheet adds or removes a value; Clear and Done end
     it. A field picks this or `TableMultiSelect` by width. -->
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
			@remove="model = model.filter((picked) => picked !== value)"
		/>
		<span v-if="!model.length" class="truncate text-ink-gray-4">
			{{ placeholder ?? __("Select") }}
		</span>
		<template #sheet>
			<PickerSheet
				v-model:open="open"
				v-model:query="query"
				:title="label || placeholder || __(doctype)"
				:sections="[{ options }]"
				:picked="model"
				searchable
				multiple
				:loading="search.loading.value"
				:creatable="creatable"
				:clearable="!!model.length"
				@pick="toggle"
				@create="emit('create', $event)"
				@clear="model = []"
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

const options = computed(() => pickedOptions(search.data.value ?? [], model.value, props.titles));

function labelOf(value: string) {
	const found = search.data.value?.find((option) => option.value === value);
	return props.titles?.[value] ?? found?.label ?? value;
}

function toggle(value: string) {
	model.value = model.value.includes(value)
		? model.value.filter((picked) => picked !== value)
		: [...model.value, value];
}

// The text last asked for: an open resets the typed text, which must not ask for "" twice.
let asked: string | null = null;

function load(text = "", fresh = false) {
	asked = text;
	void search.search(text, { fresh });
}

const searchFor = debounce((text: string) => text !== asked && load(text), 300);

watch(open, (isOpen) => isOpen && load(""));
watch(query, (text) => open.value && searchFor(text.trim()));

onBeforeUnmount(() => searchFor.cancel());

defineExpose<TableMultiSelectExposed>({
	search: (text, { fresh = false } = {}) => load(text, fresh),
	focus: () => trigger.value?.focus(),
});
</script>
