<template>
	<Phone
		:modelValue="modelValue"
		v-bind="{ ...frame, ...(row ? { variant: 'ghost' } : {}) }"
		autocomplete="off"
		:placeholder="field.placeholder"
		:required="field.reqd"
		:disabled="field.readOnly"
		@update:modelValue="(value) => emit('update:modelValue', value)"
		@change="(value) => emit('change', value)"
	>
		<template v-if="!panel && field.description && !error?.length" #description>
			<FieldDescription :html="field.description" />
		</template>
		<!-- A grid cell passes its row, and draws no actions; an empty suffix would still pad the input. -->
		<template v-if="!row && actions" #suffix>
			<FieldActionButtons :field="field" :value="modelValue" :record="record" />
		</template>
	</Phone>
</template>

<script setup lang="ts">
// Saves desk's `"<dial code>-<number>"`; Frappe refuses a Phone value with no dial code.
import { inject } from "vue";
import Phone from "../Phone/Phone.vue";
import FieldActionButtons from "./FieldActionButtons.vue";
import { FieldActionsKey } from "./types";
import type { FieldComponentEmits, FieldComponentProps } from "./types";
import FieldDescription from "./FieldDescription.vue";
import { useInputFrame } from "./inputFrame";

const props = defineProps<FieldComponentProps>();
const emit = defineEmits<FieldComponentEmits>();
const frame = useInputFrame(props);
const actions = inject(FieldActionsKey, null);
</script>
