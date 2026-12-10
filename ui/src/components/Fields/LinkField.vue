<template>
	<LinkValue
		v-if="field.readOnly"
		:text="title ?? value"
		:href="record.href.value"
		:label="field.label"
		:description="field.description"
		:required="field.reqd"
		:error="error"
		@open="record.open"
	>
		<template #prefix>
			<LinkMark
				class="me-1.5"
				:source="field.linkMark"
				:value="mark"
				:text="title ?? value"
			/>
		</template>
	</LinkValue>
	<Link
		v-else
		ref="link"
		v-model="value"
		v-model:open="open"
		:doctype="field.options ?? ''"
		:filters="field.filters"
		:groups="field.groups"
		:title="isName ? value ?? undefined : title"
		:idLabels="isName"
		:label="field.label"
		:description="field.description"
		:placeholder="field.placeholder"
		:required="field.reqd"
		:error="error"
		:panel="panel"
		:extraOptions="extraOptions"
		:href="record.href.value"
		:creatable="linkCreate.creatable.value"
		@create="linkCreate.create"
		@redirect="record.open"
	>
		<template v-if="!panel && field.description && !error?.length" #description>
			<FieldDescription :html="field.description" />
		</template>
		<template #prefix>
			<LinkMark
				:class="panel ? 'me-0.5' : 'me-1.5'"
				:source="field.linkMark"
				:value="mark"
				:text="title ?? value"
			/>
		</template>
		<!-- Forward any slots (e.g. a #prefix affordance) on to the Link control. -->
		<template v-for="(_, name) in $slots" #[name]="slotProps" :key="name">
			<slot :name="name" v-bind="slotProps" />
		</template>
		<template #item-create="{ query }">
			<span class="truncate">{{ linkCreate.label(query) }}</span>
		</template>
	</Link>
</template>

<script setup lang="ts">
import { computed, inject, ref } from "vue";
import { Link } from "../Link";
import type { LinkExposed, LinkOption } from "../Link";
import { LinkTitlesKey } from "./types";
import type { FieldComponentEmits, FieldComponentProps } from "./types";
import { useLinkCreate } from "./useLinkCreate";
import { useLinkMark } from "./useLinkMark";
import { useRecordLink } from "./useRecordLink";
import { useLinkTitle } from "../Link/useLinkTitle";
import LinkMark from "./LinkMark.vue";
import LinkValue from "./LinkValue.vue";
import FieldDescription from "./FieldDescription.vue";

const props = defineProps<
	FieldComponentProps & {
		/** Passed on to the Link: listed first, and a value among them is no record. */
		extraOptions?: LinkOption[];
	}
>();
const emit = defineEmits<FieldComponentEmits>();

const titles = inject(LinkTitlesKey, null);
const link = ref<LinkExposed | null>(null);
const open = ref(!!props.openPicker);

// `name` stores the ID, so show the ID, not the title.
const isName = computed(() => props.field.fieldname === "name");

const value = computed<string | null>({
	get: () => props.modelValue ?? null,
	// A selection is a commit for a picker: sync the value and fire the trigger.
	set: (v) => {
		emit("update:modelValue", v);
		emit("change", v);
	},
});

const linkCreate = useLinkCreate({
	doctype: () => props.field.options ?? "",
	filters: () => props.field.filters,
	disabled: () => Boolean(props.field.readOnly),
	open,
	link,
	select: (name) => (value.value = name),
});

const extraValue = computed(() =>
	props.extraOptions?.find((option) => option.value === props.modelValue)
);
const recordName = computed(() => (extraValue.value ? null : value.value));

const record = useRecordLink(() => props.field.options ?? "", recordName);

const mark = useLinkMark(
	() => props.field,
	() => recordName.value
);

const knownTitle = computed(() =>
	isName.value
		? undefined
		: extraValue.value?.label ??
		  (props.modelValue
				? titles?.value[`${props.field.options}::${props.modelValue}`]
				: undefined) ??
		  linkCreate.title(props.modelValue)
);

// A value the host holds no title for reads its own; `name` shows the ID.
const readTitle = useLinkTitle(
	() => props.field.options,
	() => value.value,
	() => !isName.value && !knownTitle.value
);

const title = computed(() => knownTitle.value ?? readTitle.value);
</script>
