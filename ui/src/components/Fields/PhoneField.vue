<template>
	<Phone
		:modelValue="modelValue"
		v-bind="{ ...frame, ...(row ? { variant: 'ghost' } : {}) }"
		autocomplete="off"
		:placeholder="field.placeholder"
		:required="field.reqd"
		:disabled="field.readOnly"
		@update:modelValue="(value) => emit('update:modelValue', value)"
		@change="onChange"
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
import { inject, onBeforeUnmount } from "vue";
import Phone from "../Phone/Phone.vue";
import FieldActionButtons from "./FieldActionButtons.vue";
import { DocKey, FieldActionsKey } from "./types";
import type { FieldComponentEmits, FieldComponentProps } from "./types";
import FieldDescription from "./FieldDescription.vue";
import { useInputFrame } from "./inputFrame";

const props = defineProps<FieldComponentProps>();
const emit = defineEmits<FieldComponentEmits>();
const frame = useInputFrame(props);
const actions = inject(FieldActionsKey, null);
const doc = inject(DocKey, null);

let isClosing = false;
onBeforeUnmount(() => (isClosing = true));

function onChange(value: string) {
	if (isClosing && isDropped(value)) return;
	emit("change", value);
}

// The control commits as it closes, which only a panel row needs: an outside press closes the row before
// focus leaves it, and its Escape has put the old value back on the record. In a grid or a form the control
// can close because its row was deleted; an edit left there stays pending until the save.
function isDropped(value: string) {
	if (!props.panel) return true;
	const record = doc?.value;
	const { fieldname } = props.field;
	return !!record && fieldname in record && record[fieldname] !== value;
}
</script>
