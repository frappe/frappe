<template>
	<MultiSelect
		v-model="model"
		:options="options"
		:label="label"
		:description="description"
		:placeholder="placeholder"
		:required="required"
		:error="error"
		:disabled="disabled"
		:loading="search.loading.value && !search.data.value"
		:open="open"
		:query="query"
		@update:open="onOpen"
		@update:query="onQuery"
	>
		<template v-if="$slots.description" #description>
			<slot name="description" />
		</template>
		<!-- Selected links as white chips, replacing the default "N selected" summary. The form's
		     border and 3px padding inset a chip by 4px, so its 8px corners sit inside the box's 12px ones. -->
		<template #trigger="{ open, selectedOptions, toggleOpen }">
			<button
				ref="trigger"
				type="button"
				:disabled="disabled"
				:data-state="open ? 'open' : 'closed'"
				class="flex w-full cursor-pointer items-center gap-1.5 text-left text-ink-gray-7 outline-none disabled:cursor-not-allowed disabled:text-ink-gray-4"
				:class="
					panel
						? 'min-h-7 rounded-4 px-2 py-1'
						: 'min-h-9 rounded-6 border border-[--surface-gray-2] bg-surface-gray-2 py-[3px] pe-2 ps-[3px] transition-colors hover:border-outline-elevation-2 hover:bg-surface-gray-3 focus-visible:ring-2 data-[state=open]:ring-2 ring-outline-gray-3 disabled:bg-surface-gray-1'
				"
				@click="toggleOpen"
			>
				<div class="flex min-w-0 flex-1 flex-wrap items-center gap-1">
					<SelectedChip
						v-for="option in selectedOptions"
						:key="option.value"
						:label="option.label"
						:panel="panel"
						:removable="disabled ? undefined : true"
						@remove="removeTag(option.value)"
					/>

					<span
						v-if="!selectedOptions.length"
						class="text-base leading-5 text-ink-gray-4"
						:class="panel ? '' : 'px-[5px]'"
					>
						{{ placeholder ?? "Select" }}
					</span>
				</div>

				<span
					:class="[
						'lucide-chevron-down size-4 shrink-0 text-ink-gray-4 transition-transform',
						open && 'rotate-180',
					]"
				/>
			</button>
		</template>

		<!-- Footer: Create (via `@create`) and Clear All; hidden when empty. -->
		<template #footer="{ clear, close, selectedOptions, query }">
			<div
				v-if="creatable || selectedOptions.length"
				class="flex items-center justify-between gap-2 border-t border-outline-gray-1 px-2 py-1.5"
			>
				<Button v-if="creatable" variant="ghost" size="sm" @click="create(query, close)">
					<template #prefix>
						<span class="lucide-plus size-4" />
					</template>
					<slot name="create" :query="query">
						{{ query.trim() ? __('Create "{0}"', [query.trim()]) : __("Create") }}
					</slot>
				</Button>
				<Button
					v-if="selectedOptions.length"
					variant="ghost"
					size="sm"
					class="ml-auto"
					@click="clear"
				>
					Clear All
				</Button>
			</div>
		</template>
	</MultiSelect>
</template>

<script setup lang="ts">
// Link-backed multiselect: `Link` for an array of link names. Owns the
// link search, the white-chip trigger, and the `creatable` footer.
import { computed, ref, useTemplateRef, watch } from "vue";
import { MultiSelect, Button, debounce } from "frappe-ui";
import SelectedChip from "./SelectedChip.vue";
import { useLinkSearch } from "../../composables/useLinkSearch";
import { translate as __ } from "../../utils/translate";
import type {
	TableMultiSelectEmits,
	TableMultiSelectExposed,
	TableMultiSelectOption,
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
const trigger = useTemplateRef<HTMLButtonElement>("trigger");
// Held here because listening to `update:query` makes MultiSelect leave the query to us.
const query = ref("");

const search = useLinkSearch(
	() => props.doctype,
	() => props.filters
);

function loadOptions(txt = "", fresh = false) {
	void search.search(txt, { fresh });
}

function onOpen(isOpen: boolean) {
	open.value = isOpen;
	if (isOpen) loadOptions("");
}

function create(typed: string, close: () => void) {
	emit("create", typed);
	query.value = "";
	close();
}

const searchFor = debounce((txt: string) => loadOptions(txt || ""), 300);

function onQuery(txt: string) {
	query.value = txt;
	searchFor(txt);
}

function removeTag(v: string) {
	model.value = model.value.filter((selected) => selected !== v);
}

// Keep selected values in the options even when absent from search results, so
// MultiSelect can still resolve their chip labels.
const options = computed<TableMultiSelectOption[]>(() => {
	const found: TableMultiSelectOption[] = (search.data.value ?? []).map(({ label, value }) => ({
		label,
		value,
	}));
	const present = new Set(found.map((o) => o.value));
	const selectedOnly = model.value
		.filter((v) => !present.has(v))
		.map((v) => ({ label: props.titles?.[v] ?? v, value: v }));
	return [...selectedOnly, ...found];
});

watch([() => props.doctype, () => props.filters], () => loadOptions(""), {
	immediate: true,
	deep: true,
});

defineExpose<TableMultiSelectExposed>({
	search: (text, { fresh = false } = {}) => loadOptions(text, fresh),
	focus: () => trigger.value?.focus(),
});
</script>
