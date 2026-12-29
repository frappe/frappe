<template>
	<ReadValue
		:text="text"
		:label="field.label"
		:description="field.description"
		:required="field.reqd"
		:error="error"
	>
		<template v-if="address?.kind === 'mail'" #default>
			<a
				:href="address.href"
				data-slot="mail-link"
				class="text-ink-gray-8 underline-offset-2 hover:underline"
				>{{ text }}</a
			>
		</template>
		<template v-else-if="address?.kind === 'web'" #default>
			{{ text }}
			<DataOpenLink :address="address" class="inline-grid align-middle" />
		</template>
		<template v-else-if="field.fieldtype === 'Color' && !field.masked" #default>
			<ColorSwatch :field="field" :value="modelValue" class="me-2.5" />{{ text }}
		</template>
		<template v-else-if="field.fieldtype === 'Icon' && modelValue && !field.masked" #default>
			<SpriteIcon
				:name="modelValue"
				class="me-2 inline-block align-text-bottom text-ink-gray-7"
			/>{{ text }}
		</template>
		<template v-if="phone && !row" #suffix>
			<FieldActionButtons :field="field" :value="modelValue" :record="record" />
		</template>
	</ReadValue>
</template>

<script setup lang="ts">
import { computed, inject } from "vue";
import ReadValue from "./ReadValue.vue";
import ColorSwatch from "./ColorSwatch.vue";
import SpriteIcon from "../IconPicker/SpriteIcon.vue";
import DataOpenLink from "./DataOpenLink.vue";
import FieldActionButtons from "./FieldActionButtons.vue";
import { dataHref } from "./dataOptions";
import { DocKey, ParentDocKey, isPhoneField } from "./types";
import { NUMBER_FIELDTYPES } from "../FormLayout/formatNumber";
import { useFieldDisplay } from "../FormLayout/useFieldDisplay";
import type { FieldComponentProps } from "./types";

// `format`: a date or time field's own format, which a host hands the picker this replaces.
const props = defineProps<FieldComponentProps & { format?: string }>();

const doc = inject(DocKey, null);
const parentDoc = inject(ParentDocKey, null);
const display = useFieldDisplay();

const text = computed(() => {
	const { field, modelValue } = props;
	const unset = modelValue == null || modelValue === "";
	const zero = unset && !field.masked && NUMBER_FIELDTYPES.includes(field.fieldtype);
	const value = zero ? 0 : modelValue;
	return display(
		field,
		value,
		{
			doc: doc?.value,
			row: props.row,
			parentDoc: parentDoc?.value,
		},
		props.format
	);
});

const address = computed(() => dataHref(props.field, props.modelValue));
const phone = computed(() => !props.field.masked && isPhoneField(props.field));
</script>
