<template>
	<ChoiceSheet
		v-if="isPhone"
		v-model="value"
		v-model:open="open"
		:choices="options"
		:field="field"
		:error="error"
		:panel="panel"
		:error-id="errorId"
	/>
	<Select
		v-else
		v-model="value"
		v-model:open="open"
		:options="options"
		v-bind="frame"
		:placeholder="field.placeholder"
		:required="field.reqd"
		:disabled="field.readOnly"
	>
		<template v-if="!panel && field.description && !error?.length" #description>
			<FieldDescription :html="field.description" />
		</template>
	</Select>
</template>

<script setup lang="ts">
import { computed, ref } from "vue";
import { Select } from "frappe-ui";
import { fieldChoices } from "./choices";
import type { FieldComponentEmits, FieldComponentProps } from "./types";
import FieldDescription from "./FieldDescription.vue";
import ChoiceSheet from "./ChoiceSheet.vue";
import { usePickerFrame } from "./inputFrame";
import { usePhone } from "../../composables/usePhone";

const props = defineProps<FieldComponentProps>();
const emit = defineEmits<FieldComponentEmits>();
// On a side panel row the list opens over the row, as CRM draws it.
const frame = usePickerFrame(props, { overRow: true });
const open = ref(!!props.openPicker);
// Below 640px the choices open in a sheet, also in a panel row.
const isPhone = usePhone();

const value = computed<string | null>({
	get: () => props.modelValue ?? null,
	// A selection is a commit for a picker: sync the value and fire the trigger.
	set: (v) => {
		emit("update:modelValue", v);
		emit("change", v);
	},
});

/** Frappe `Select` options are a newline-joined string in meta; a script may set labelled pairs. */
const options = computed(() => fieldChoices(props.field));
</script>
