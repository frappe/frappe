<template>
	<TextInput
		type="tel"
		:modelValue="modelValue"
		v-bind="frame"
		:placeholder="field.placeholder"
		:required="field.reqd"
		:disabled="field.readOnly"
		@update:modelValue="(value: any) => emit('update:modelValue', value)"
		@change="(e: Event) => emit('change', (e.target as HTMLInputElement).value)"
	>
		<template v-if="!panel && field.description && !error?.length" #description>
			<FieldDescription :html="field.description" />
		</template>
		<!-- A grid cell passes its row, and draws no actions; an empty suffix would still pad the input. -->
		<template v-if="!row && actions" #suffix>
			<FieldActionButtons :field="field" :value="modelValue" :record="record" />
		</template>
	</TextInput>
</template>

<script setup lang="ts">
// Minimal `type=tel` text box; value is the raw string. Core's `controls/phone.js`
// adds an ISD picker and stores a composite `"ISD-number"` — a later upgrade.
import { inject } from "vue";
import { TextInput } from "frappe-ui";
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
