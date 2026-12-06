<!-- `Link` on a phone, for the kit's Link and Dynamic Link fields: the props, slots and exposed
     methods they use, drawn as a box that opens a BottomSheet. The sheet searches as `Link` does
     (`search_link`, `groups` as sections, record titles) and ends in Create and Clear. Not
     supported: `editable`, `redirectable` without `href`, and Combobox slots other than `prefix`,
     `item-prefix` and `item-create`. -->
<template>
	<PickerTrigger
		ref="trigger"
		v-model:open="open"
		:text="title ?? model"
		:placeholder="placeholder ?? `Search ${doctype.toLowerCase()}`"
		:label="label"
		:description="description"
		:required="required"
		:error="error"
		:disabled="disabled"
		:panel="panel"
	>
		<template v-if="$slots.prefix && model" #prefix><slot name="prefix" /></template>
		<template v-if="$slots.description" #description><slot name="description" /></template>
		<template v-if="href && model" #suffix>
			<RecordAnchor
				:href="href"
				:aria-label="openLabel"
				:title="openLabel"
				data-slot="redirect"
				class="grid size-5 shrink-0 place-items-center rounded-1 text-ink-gray-5"
				@open="emit('redirect', model!)"
				@click.stop
			>
				<span class="lucide-arrow-up-right size-4" />
			</RecordAnchor>
		</template>
		<template #sheet="{ rowLabel, dismiss }">
			<PickerSheet
				v-model:open="open"
				v-model:query="query"
				:title="label || rowLabel || placeholder || __(doctype)"
				:sections="sheetSections"
				:picked="model ? [model] : []"
				searchable
				:loading="searches.loading.value"
				:creatable="creatable"
				:clearable="!disabled && !!model"
				@pick="model = $event"
				@create="emit('create', $event)"
				@clear="model = null"
				@dismiss="dismiss"
			>
				<template v-if="$slots['item-prefix']" #item-prefix="slotProps">
					<slot name="item-prefix" v-bind="slotProps" />
				</template>
				<template #create="{ query: typed }">
					<slot name="item-create" :query="typed">{{ __("Create new") }}</slot>
				</template>
			</PickerSheet>
		</template>
	</PickerTrigger>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, ref, useTemplateRef, watch } from "vue";
import { debounce } from "frappe-ui";
import { translate as __ } from "../../utils/translate";
import PickerSheet from "../PickerSheet/PickerSheet.vue";
import PickerTrigger from "../PickerSheet/PickerTrigger.vue";
import type { PickerSheetSection } from "../PickerSheet/types";
import RecordAnchor from "./RecordAnchor.vue";
import { useLinkOptions } from "./useLinkOptions";
import type { LinkEmits, LinkExposed, LinkProps } from "./types";

const props = withDefaults(defineProps<LinkProps>(), {
	filters: () => ({}),
	creatable: false,
	href: null,
	disabled: false,
});

const emit = defineEmits<LinkEmits>();
const model = defineModel<string | null>({ default: null });
const open = defineModel<boolean>("open", { default: false });
const query = ref("");
const trigger = useTemplateRef<{ focus: () => void }>("trigger");

const { searches, grouped, flat, titleOption, load, refresh } = useLinkOptions(props, model, open);

const title = computed(
	() =>
		titleOption.value?.label ??
		flat.value.find((option) => option.value === model.value)?.label
);

// Until the search finds the value, its title leads the list, above any section; not under a
// typed search, which it may not match.
const sheetSections = computed<PickerSheetSection[]>(() => [
	...(titleOption.value && !query.value.trim() ? [{ options: [titleOption.value] }] : []),
	...(grouped.value?.map(({ group, options }) => ({ label: group, options })) ?? [
		{ options: flat.value },
	]),
]);

const openLabel = computed(() => __("Open {0}", [title.value ?? model.value]));

const searchFor = debounce((text: string) => refresh(text), 300);

watch(open, (isOpen) => (isOpen ? refresh() : searchFor.cancel()), { immediate: true });
watch(query, (text) => open.value && searchFor(text.trim()));

onBeforeUnmount(() => searchFor.cancel());

defineExpose<LinkExposed>({
	reload: () => load(""),
	search: (text, { fresh = false } = {}) => load(text, fresh),
	focus: () => trigger.value?.focus(),
});
</script>
