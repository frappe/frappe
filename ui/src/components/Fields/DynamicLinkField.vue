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
	/>
	<component
		:is="isPhone ? LinkSheet : Link"
		v-else
		ref="link"
		v-model="value"
		v-model:open="open"
		:doctype="doctype"
		:filters="field.filters"
		:title="title"
		:label="field.label"
		:description="field.description"
		:placeholder="field.placeholder"
		:required="field.reqd"
		:error="error"
		:panel="panel"
		:disabled="!doctype"
		:href="record.href.value"
		:creatable="linkCreate.creatable.value"
		@create="linkCreate.create"
		@redirect="record.open"
	>
		<template v-if="!panel && field.description && !error?.length" #description>
			<FieldDescription :html="field.description" />
		</template>
		<template #item-create="{ query }">
			<span class="truncate">{{ linkCreate.label(query) }}</span>
		</template>
	</component>
</template>

<script setup lang="ts">
// Dynamic Link: the target doctype is named by a sibling field (`field.options`),
// resolved via `pickSiblingValue` (row → doc → parent). Disabled until it has a value.
import { computed, inject, ref } from "vue";
import { Link } from "../Link";
import LinkSheet from "../Link/LinkSheet.vue";
import { usePhone } from "../../composables/usePhone";
import type { LinkExposed } from "../Link";
import { DocKey, LinkTitlesKey, ParentDocKey } from "./types";
import { pickSiblingValue } from "../FormLayout/pickSiblingValue";
import type { FieldComponentEmits, FieldComponentProps } from "./types";
import { useLinkCreate } from "./useLinkCreate";
import { useRecordLink } from "./useRecordLink";
import { useLinkTitle } from "../Link/useLinkTitle";
import LinkValue from "./LinkValue.vue";
import FieldDescription from "./FieldDescription.vue";

const props = defineProps<FieldComponentProps>();
const emit = defineEmits<FieldComponentEmits>();

const doc = inject(DocKey, null);
const parentDoc = inject(ParentDocKey, null);
const titles = inject(LinkTitlesKey, null);
const link = ref<LinkExposed | null>(null);
// Below 640px the picker opens in a sheet, with the same props and slots.
const isPhone = usePhone();

const doctype = computed<string>(() => {
	const sibling = props.field.options;
	const dt = sibling
		? pickSiblingValue(
				{ row: props.row, doc: doc?.value, parentDoc: parentDoc?.value },
				sibling
		  )
		: null;
	return typeof dt === "string" ? dt : "";
});

// A Dynamic Link with no doctype is disabled, so a pointer open leaves it shut.
const open = ref(!!props.openPicker && !!doctype.value);

const value = computed<string | null>({
	get: () => props.modelValue ?? null,
	set: (v) => {
		emit("update:modelValue", v);
		emit("change", v);
	},
});

const linkCreate = useLinkCreate({
	doctype,
	filters: () => props.field.filters,
	disabled: () => Boolean(props.field.readOnly),
	open,
	link,
	select: (name) => (value.value = name),
});

const record = useRecordLink(doctype, value);

const knownTitle = computed(
	() =>
		(value.value ? titles?.value[`${doctype.value}::${value.value}`] : undefined) ??
		linkCreate.title(value.value)
);

// A value the host holds no title for reads its own.
const readTitle = useLinkTitle(doctype, value, () => !knownTitle.value);

const title = computed(() => knownTitle.value ?? readTitle.value);
</script>
