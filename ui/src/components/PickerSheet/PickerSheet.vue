<!-- A picker's list on a phone: a frappe-ui BottomSheet with an optional search, the options in
     sections, a check on each picked value, then Create and Clear. One pick closes it; with
     `multiple` a tap adds or removes a value and Done closes it. -->
<template>
	<BottomSheet v-model:open="open" :title="title">
		<div class="flex flex-col px-2 pb-8" data-picker-sheet>
			<div v-if="searchable" class="px-2 pb-2">
				<TextInput
					v-model="query"
					type="search"
					size="md"
					:placeholder="__('Search')"
					:aria-label="__('Search')"
				>
					<template #prefix>
						<span class="lucide-search size-4 text-ink-gray-5" aria-hidden="true" />
					</template>
				</TextInput>
			</div>
			<section
				v-for="(section, index) in shownSections"
				:key="section.label ?? index"
				class="flex flex-col"
			>
				<h3 v-if="section.label" class="px-3 pb-1 pt-3 text-sm text-ink-gray-5">
					{{ section.label }}
				</h3>
				<!-- A native button around the row: an app that registers frappe-ui's Button globally
				     would turn ItemListRow's `as="button"` into that component. -->
				<button
					v-for="item in section.options"
					:key="item.value"
					type="button"
					:class="ROW_BUTTON"
					:aria-pressed="isPicked(item.value)"
					@click="pick(item.value)"
				>
					<ItemListRow
						size="lg"
						:selected="isPicked(item.value)"
						class="gap-3"
						:class="{ 'hover:bg-surface-gray-2': !isPicked(item.value) }"
					>
						<template v-if="$slots['item-prefix']" #prefix>
							<slot
								name="item-prefix"
								:item="item"
								:query="query"
								:selected="isPicked(item.value)"
							/>
						</template>
						<span class="flex min-w-0 flex-col gap-0.5">
							<span class="truncate text-ink-gray-8">{{ item.label }}</span>
							<span
								v-if="item.description"
								class="truncate text-base text-ink-gray-5"
							>
								{{ item.description }}
							</span>
						</span>
						<template v-if="isPicked(item.value)" #suffix>
							<span class="lucide-check size-4 text-ink-gray-7" aria-hidden="true" />
						</template>
					</ItemListRow>
				</button>
			</section>
			<p v-if="!hasOptions" class="px-3 py-6 text-center text-base text-ink-gray-5">
				{{ emptyText }}
			</p>
			<button
				v-if="creatable"
				type="button"
				:class="[ROW_BUTTON, 'mt-1 border-t border-outline-gray-1 pt-1']"
				data-slot="create"
				@click="create"
			>
				<ItemListRow size="lg" class="gap-3 hover:bg-surface-gray-2">
					<template #prefix
						><span class="lucide-plus size-4" aria-hidden="true"
					/></template>
					<span class="block truncate text-ink-gray-8">
						<slot name="create" :query="query.trim()">{{ __("Create new") }}</slot>
					</span>
				</ItemListRow>
			</button>
			<button
				v-if="clearable && !multiple"
				type="button"
				:class="[ROW_BUTTON, 'mt-1 border-t border-outline-gray-1 pt-1']"
				data-slot="clear"
				@click="clear"
			>
				<ItemListRow size="lg" class="gap-3 hover:bg-surface-gray-2">
					<template #prefix
						><span class="lucide-x size-4" aria-hidden="true"
					/></template>
					{{ __("Clear") }}
				</ItemListRow>
			</button>
			<div v-if="multiple" class="flex gap-2 px-2 pt-3">
				<Button
					v-if="clearable"
					class="flex-1"
					size="lg"
					:label="__('Clear')"
					@click="emit('clear')"
				/>
				<Button
					class="flex-1"
					size="lg"
					variant="solid"
					:label="__('Done')"
					@click="open = false"
				/>
			</div>
		</div>
	</BottomSheet>
</template>

<script setup lang="ts">
import { computed, watch } from "vue";
import { BottomSheet, Button, ItemListRow, TextInput } from "frappe-ui";
import { translate as __ } from "../../utils/translate";
import type { PickerSheetSection } from "./types";

const props = defineProps<{
	title?: string;
	sections: PickerSheetSection[];
	/** The values that show a check. */
	picked: string[];
	/** Draws the search box; the host searches on `query`, unless `filterable`. */
	searchable?: boolean;
	/** The sheet filters the options by `query` itself. */
	filterable?: boolean;
	loading?: boolean;
	/** A Create row, labelled by the `create` slot; it emits `create` with the typed text. */
	creatable?: boolean;
	/** A Clear row, or with `multiple` a Clear button; it emits `clear`. */
	clearable?: boolean;
	/** A tap adds or removes a value and keeps the sheet open; Done closes it. */
	multiple?: boolean;
}>();

const emit = defineEmits<{
	pick: [value: string];
	create: [query: string];
	clear: [];
	/** Closed with no pick, Create or Clear: by swipe, outside tap, Esc, Done or the picked row. */
	dismiss: [];
}>();

const open = defineModel<boolean>("open", { default: false });
const query = defineModel<string>("query", { default: "" });

// Set when a row ends the sheet, so its close is not a dismiss.
let settled = false;

watch(open, (isOpen) => {
	if (isOpen) {
		query.value = "";
		settled = false;
	} else if (!settled) emit("dismiss");
});

const shownSections = computed(() => {
	const text = query.value.trim().toLowerCase();
	const sections =
		props.filterable && text
			? props.sections.map((section) => ({
					...section,
					options: section.options.filter((item) =>
						item.label.toLowerCase().includes(text)
					),
			  }))
			: props.sections;
	return sections.filter((section) => section.options.length);
});

const hasOptions = computed(() => shownSections.value.length > 0);

const emptyText = computed(() => {
	if (props.loading) return __("Loading...");
	return query.value.trim()
		? __('No results for "{0}"', [query.value.trim()])
		: __("No options");
});

const ROW_BUTTON =
	"block w-full rounded-4 text-start outline-none focus-visible:ring-2 focus-visible:ring-outline-gray-3";

const isPicked = (value: string) => props.picked.includes(value);

// A single pick of the value already picked changes nothing: the sheet just closes.
function pick(value: string) {
	if (props.multiple) return emit("pick", value);
	settled = !isPicked(value);
	open.value = false;
	if (settled) emit("pick", value);
}

// The host reads what it needs to create before the sheet closes.
function create() {
	settled = true;
	emit("create", query.value.trim());
	open.value = false;
}

function clear() {
	settled = true;
	open.value = false;
	emit("clear");
}
</script>
