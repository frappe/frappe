<!-- A Select or Autocomplete field on a phone: its box opens a BottomSheet of the choices, with a
     search past 12 of them. An empty choice is not a row; the sheet offers Clear instead, unless
     the field is required, and a Select only when it has an empty choice to clear to. -->
<template>
	<PickerTrigger
		v-model:open="open"
		:text="shown"
		:placeholder="field.placeholder"
		:label="field.label"
		:description="field.description"
		:required="field.reqd"
		:error="error"
		:disabled="field.readOnly"
		:panel="panel"
		:panel-error-id="errorId"
	>
		<template v-if="field.description && !error?.length" #description>
			<FieldDescription :html="field.description" />
		</template>
		<template #sheet="{ rowLabel, dismiss }">
			<PickerSheet
				v-model:open="open"
				:title="field.label || rowLabel || field.placeholder"
				:sections="[{ options: rows }]"
				:picked="value == null ? [] : [String(value)]"
				:searchable="rows.length > SEARCH_FROM"
				filterable
				:clearable="clearable"
				@pick="value = $event"
				@clear="value = freeClear ? null : ''"
				@dismiss="dismiss"
			/>
		</template>
	</PickerTrigger>
</template>

<script setup lang="ts">
import { computed } from "vue";
import PickerSheet from "../PickerSheet/PickerSheet.vue";
import PickerTrigger from "../PickerSheet/PickerTrigger.vue";
import FieldDescription from "./FieldDescription.vue";
import type { FieldComponentProps, OptionChoice } from "./types";

const props = defineProps<
	Omit<FieldComponentProps, "modelValue" | "openPicker"> & {
		choices: OptionChoice[];
		/** Autocomplete clears to nothing; a Select only to an empty choice it offers. */
		freeClear?: boolean;
	}
>();

const value = defineModel<string | null>({ default: null });
const open = defineModel<boolean>("open", { default: false });

const SEARCH_FROM = 12;

const rows = computed(() => props.choices.filter((choice) => choice.value !== ""));

const shown = computed(
	() => props.choices.find((choice) => choice.value === value.value)?.label ?? value.value
);

const clearable = computed(
	() =>
		!!value.value &&
		!props.field.reqd &&
		(props.freeClear || props.choices.some((choice) => choice.value === ""))
);
</script>
