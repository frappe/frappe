<template>
	<Combobox
		ref="comboboxRef"
		v-model="model"
		v-model:open="open"
		class="group !gap-1 [&_[data-slot=input]:disabled]:text-ink-gray-4"
		:class="{ 'w-full': panel, [DISABLED]: disabled }"
		:variant="panel ? 'ghost' : undefined"
		:size="panel ? 'sm' : undefined"
		:label="panel ? undefined : label"
		:description="panel ? undefined : description"
		:error="panel ? undefined : error"
		:required="required"
		:options="linkOptions"
		:filterable="!idLabels"
		:disabled="disabled"
		:placeholder="shownPlaceholder"
		:loading="options.loading.value && !options.data.value"
		@input="onInput(($event.target as HTMLInputElement).value)"
		@focus="onFocus"
	>
		<template v-for="(_, name) in forwardedSlots" #[name]="slotProps" :key="name">
			<slot :name="name" v-bind="slotProps" />
		</template>

		<template v-if="panel" #footer><PickerListFit /></template>

		<template v-if="slots.suffix" #suffix="suffixProps">
			<slot name="suffix" v-bind="suffixProps" />
		</template>
		<template v-else-if="showRedirect || showEdit || showClear" #suffix>
			<button
				v-if="showClear"
				type="button"
				aria-label="Clear"
				data-slot="clear"
				class="group-hover:grid group-focus:grid group-focus-within:grid hidden size-4 place-items-center rounded-1 text-ink-gray-5 hover:bg-surface-gray-3 hover:text-ink-gray-7 focus:outline-none focus-visible:ring-2 focus-visible:ring-outline-gray-3"
				@click.stop="clearValue"
				@pointerdown.stop
			>
				<span class="lucide-x size-3.5" />
			</button>
			<button
				v-if="showEdit"
				type="button"
				aria-label="Edit linked record"
				data-slot="edit"
				class="group-hover:grid group-focus:grid group-focus-within:grid hidden size-4 place-items-center rounded-1 text-ink-gray-5 hover:bg-surface-gray-3 hover:text-ink-gray-7 focus:outline-none focus-visible:ring-2 focus-visible:ring-outline-gray-3"
				@click.stop="emit('edit', model!)"
				@pointerdown.stop
			>
				<span class="lucide-square-pen size-3.5" />
			</button>
			<RecordAnchor
				v-if="showRedirect && href"
				:href="href"
				:aria-label="openLabel"
				:title="openLabel"
				data-slot="redirect"
				class="group-hover:grid group-focus:grid group-focus-within:grid hidden size-4 place-items-center rounded-1 text-ink-gray-5 hover:bg-surface-gray-3 hover:text-ink-gray-7 focus:outline-none focus-visible:ring-2 focus-visible:ring-outline-gray-3"
				@open="emit('redirect', model!)"
				@pointerdown.stop
			>
				<span class="lucide-arrow-up-right size-3.5" />
			</RecordAnchor>
			<button
				v-else-if="showRedirect"
				type="button"
				:aria-label="openLabel"
				:title="openLabel"
				data-slot="redirect"
				class="group-hover:grid group-focus:grid group-focus-within:grid hidden size-4 place-items-center rounded-1 text-ink-gray-5 hover:bg-surface-gray-3 hover:text-ink-gray-7 focus:outline-none focus-visible:ring-2 focus-visible:ring-outline-gray-3"
				@click.stop="emit('redirect', model!)"
				@pointerdown.stop
			>
				<span class="lucide-arrow-up-right size-3.5" />
			</button>
		</template>

		<template v-if="slots['item-create']" #item-create="slotProps">
			<slot name="item-create" v-bind="slotProps" />
		</template>
		<template v-else #item-create="{ query }">
			<div class="flex">
				<span class="truncate">
					Create
					<span v-if="query" class="font-medium text-ink-gray-8">
						{{ query }}
					</span>
				</span>
			</div>
		</template>
	</Combobox>
</template>

<script setup lang="ts">
import { toIdOption } from "./linkOption";
import { computed, onBeforeUnmount, ref, useSlots, watch } from "vue";
import { Combobox, debounce } from "frappe-ui";
import type { ComboboxOption, ComboboxCustomOption } from "frappe-ui";
import { useLinkSearches } from "../../composables/useLinkSearch";
import { translate as __ } from "../../utils/translate";
import RecordAnchor from "./RecordAnchor.vue";
import PickerListFit from "../Fields/PickerListFit.vue";
import { useFittedPlaceholder } from "./fittedPlaceholder";
import { useLinkTitle } from "./useLinkTitle";
import { linkSections, sectionOptions } from "./linkSections";
import type { LinkExposed, LinkOption, LinkProps, LinkEmits } from "./types";

const props = withDefaults(defineProps<LinkProps>(), {
	filters: () => ({}),
	creatable: false,
	href: null,
	redirectable: false,
	editable: false,
	disabled: false,
	extraOptions: () => [],
});

// frappe-ui keeps a disabled Combobox's chevron as dark as an enabled one, and its cursor an arrow.
const DISABLED =
	"[&_[data-slot=input]]:cursor-not-allowed [&_[data-slot=chevron]]:cursor-not-allowed [&_[data-slot=chevron]_span]:!text-ink-gray-4";

const model = defineModel<string | null>({ default: null });
const open = defineModel<boolean>("open", { default: false });
const comboboxRef = ref<{ focus: () => void } | null>(null);
const placeholderText = computed(
	() => props.placeholder ?? `Search ${props.doctype.toLowerCase()}`
);
const fitted = useFittedPlaceholder(() => placeholderText.value);
const shownPlaceholder = computed(() =>
	props.panel ? fitted.placeholder.value : placeholderText.value
);

const emit = defineEmits<LinkEmits>();

// A panel row hides the mark while the user types, so the text starts at the box's padding.
const typing = ref(false);

const slots = useSlots();

const forwardedSlots = computed(() =>
	Object.fromEntries(
		Object.entries(slots).filter(
			([name]) =>
				name !== "suffix" &&
				name !== "item-create" &&
				!(name === "footer" && props.panel) &&
				!(name === "prefix" && typing.value)
		)
	)
);

// With `groups`, one search per section; else one search with the field's filters.
const sections = computed(() => linkSections(props.filters, props.groups));
const options = useLinkSearches(
	() => props.doctype,
	() => sections.value ?? [{ filters: props.filters }],
	() => props.query
);

// The search labels by title; relabelling its options by ID matches `toIdOption` on the raw rows.
const answers = computed(() =>
	props.idLabels ? options.data.value?.map((rows) => rows.map(toIdOption)) : options.data.value
);
const grouped = computed(() =>
	sections.value && answers.value ? sectionOptions(sections.value, answers.value) : null
);
const searchOptions = computed<LinkOption[]>(
	() => grouped.value?.flatMap((section) => section.options) ?? answers.value?.[0] ?? []
);

const typed = ref("");
const extraOptions = computed(() =>
	props.extraOptions.filter((option) =>
		option.label.toLowerCase().includes(typed.value.toLowerCase())
	)
);
const extraValue = computed(() =>
	props.extraOptions.find((option) => option.value === model.value)
);

// With no `title` from the caller, the value's own title is read, so it shows before the search runs.
const readTitle = useLinkTitle(
	() => props.doctype,
	model,
	() => !props.title && !props.idLabels && !extraValue.value
);
const title = computed(() => props.title || extraValue.value?.label || readTitle.value);

const createNewOption: ComboboxCustomOption = {
	type: "custom",
	key: "create",
	label: "Create New",
	slot: "create",
	// Declared, so the row stays last whatever is typed: without it the label is filtered.
	condition: () => true,
	onClick: ({ query }: { query: string }) => emit("create", query),
};

// Until the search finds the value, its title leads the list, above any section.
const titleOption = computed<LinkOption | null>(() => {
	const known = [...extraOptions.value, ...searchOptions.value].some(
		(option) => option.value === model.value
	);
	return title.value && model.value && !known
		? { label: title.value, value: model.value }
		: null;
});

const linkOptions = computed<ComboboxOption[]>(() => [
	...(titleOption.value ? [titleOption.value] : []),
	...extraOptions.value,
	...(grouped.value ?? searchOptions.value),
	...(props.creatable ? [createNewOption] : []),
]);

const showClear = computed(() => !props.disabled && !!model.value);
const showRedirect = computed(() => (!!props.href || props.redirectable) && !!model.value);
const openLabel = computed(() => {
	const option = [titleOption.value, ...searchOptions.value].find(
		(option) => option?.value === model.value
	);
	return __("Open {0}", [option?.label ?? model.value]);
});
const showEdit = computed(() => props.editable && !!model.value);

// An empty search's answer is reused this long; an open after it asks again.
const OPTIONS_MAX_AGE_MS = 60_000;
let searched: string | null = null;
let searchedAt = 0;

const loadOptions = (txt: string = "", fresh = false) => {
	searched = txt;
	searchedAt = Date.now();
	void options.search(txt, { fresh });
};

function onFocus(event: FocusEvent) {
	if (props.panel) fitted.fit(event.target as HTMLInputElement);
	showAllOptions();
}

const showAllOptions = () => {
	const expired = Date.now() - searchedAt > OPTIONS_MAX_AGE_MS;
	if (searched !== "" || expired || options.error.value) loadOptions("");
};

// The input's native event, not `update:query`: the Combobox also sets the query to the shown value.
const handleInputChange = debounce((value: string) => {
	loadOptions(value || "");
}, 300);

function onInput(value: string) {
	typing.value = !!props.panel;
	typed.value = value;
	handleInputChange(value);
}

const clearValue = () => {
	model.value = null;
	open.value = false;
	comboboxRef.value?.focus();
};

watch(
	open,
	(isOpen) => {
		if (isOpen) showAllOptions();
		else typing.value = false;
		typed.value = "";
	},
	{ immediate: true }
);
watch(model, () => (typing.value = false));

// By value: a form resolves a field's filters afresh on each render.
watch(
	[
		() => props.doctype,
		() => props.query,
		() => JSON.stringify([props.filters ?? {}, props.groups]),
	],
	() => {
		searched = null;
		if (open.value) loadOptions("");
	}
);

onBeforeUnmount(() => handleInputChange.cancel());

defineExpose<LinkExposed>({
	reload: () => loadOptions(""),
	search: (text, { fresh = false } = {}) => loadOptions(text, fresh),
	focus: () => comboboxRef.value?.focus(),
});
</script>
