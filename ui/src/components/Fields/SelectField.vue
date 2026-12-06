<template>
	<Select
		v-model="value"
		v-model:open="listOpen"
		:options="options"
		v-bind="mergeProps(frame, $attrs, phoneAttrs)"
		:placeholder="field.placeholder"
		:required="field.reqd"
		:disabled="field.readOnly"
	>
		<template v-if="!panel && field.description && !error?.length" #description>
			<FieldDescription :html="field.description" />
		</template>
	</Select>
	<PanelSelectSheet
		v-if="inSheet"
		v-model:open="open"
		:title="rowLabel || field.label || field.placeholder"
		:choices="options"
		:value="value"
		:required="!!field.reqd"
		@pick="value = $event"
	/>
</template>

<script setup lang="ts">
import { computed, inject, mergeProps, ref, watch } from "vue";
import { Select } from "frappe-ui";
import { fieldChoices } from "./choices";
import type { FieldComponentEmits, FieldComponentProps } from "./types";
import FieldDescription from "./FieldDescription.vue";
import { usePickerFrame } from "./inputFrame";
import { fieldBoxKey } from "./fieldBox";
import PanelSelectSheet from "./PanelSelectSheet.vue";
import { usePhone } from "../../composables/usePhone";

// The sheet sits beside the Select, so attributes go to the Select by hand.
defineOptions({ inheritAttrs: false });

const props = defineProps<FieldComponentProps>();
const emit = defineEmits<FieldComponentEmits>();
// On a side panel row the list opens over the row, as CRM draws it.
const frame = usePickerFrame(props, { overRow: true });
const open = ref(!!props.openPicker);

// Below 640px a panel row's choices open in a sheet: the Select stays the box and never opens.
const isPhone = usePhone();
const inSheet = computed(() => isPhone.value && !!props.panel);
const listOpen = computed({
	get: () => !inSheet.value && open.value,
	set: (next) => (open.value = next),
});
// A panel row draws the field's label beside the box: on a phone it names the box.
const box = inject(fieldBoxKey, null);
const rowLabel = computed(() => box?.value?.closest<HTMLElement>("[data-label]")?.dataset.label);
const phoneAttrs = computed(() =>
	inSheet.value && rowLabel.value ? { "aria-label": rowLabel.value } : {}
);
// Crossing 640px swaps the sheet and the list; neither opens on its own.
watch(inSheet, () => (open.value = false));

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
