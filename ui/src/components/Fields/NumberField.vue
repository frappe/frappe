<template>
	<TextInput
		ref="inputRef"
		type="text"
		:modelValue="display"
		v-bind="frame"
		:placeholder="field.placeholder"
		:required="field.reqd"
		:disabled="field.readOnly"
		@focus="onFocus"
		@blur="focused = false"
		@update:modelValue="onInput"
		@change="onChange"
	>
		<template v-if="!panel && field.description && !error?.length" #description>
			<FieldDescription :html="field.description" />
		</template>
	</TextInput>
</template>

<script setup lang="ts">
import { computed, inject, nextTick, ref } from "vue";
import { TextInput } from "frappe-ui";
import { DocKey, ParentDocKey } from "./types";
import type { FieldComponentEmits, FieldComponentProps } from "./types";
import { parseNumberText } from "./parseText";
import { useFieldDisplay } from "../FormLayout/useFieldDisplay";
import FieldDescription from "./FieldDescription.vue";
import { useInputFrame } from "./inputFrame";

const props = defineProps<
	FieldComponentProps & {
		/** No value shows as empty, not `0`: a filter input, where empty means no filter. */
		allowEmpty?: boolean;
	}
>();
const emit = defineEmits<FieldComponentEmits>();
const frame = useInputFrame(props);

// Format-on-blur / raw-on-focus (mirrors Frappe's FormattedInput): override only the
// displayed string; commit rides TextInput's native `@change`. `type="text"` because
// grouped strings aren't a valid `type="number"` value.
const focused = ref(false);
const draft = ref("");
const inputRef = ref<{ el?: HTMLInputElement } | null>(null);

// The doc, row and parent doc let a Currency field resolve its code from a sibling field.
// `ParentDocKey` is set only for a child-table row, so the dialog matches the grid.
const doc = inject(DocKey, null);
const parentDoc = inject(ParentDocKey, null);
const displayField = useFieldDisplay();

// A numeric field has no empty state — Frappe shows `0` — unless `allowEmpty`. Coerce here, not in the shared
// formatter whose `'' for empty` contract the panel relies on.
const display = computed(() => {
	if (focused.value) return draft.value;
	if (props.allowEmpty && isEmpty(props.modelValue)) return "";
	return formatted(numericValue(props.modelValue));
});

/** Treat a null/blank model value as `0` (a number field's default). */
function numericValue(value: any): any {
	return isEmpty(value) ? 0 : value;
}

function isEmpty(value: any): boolean {
	return value == null || value === "";
}

/** The value as the panel and a read-only field show it, with the site's precision and the resolved currency. */
function formatted(value: any): string {
	return displayField(props.field, value, {
		doc: doc?.value,
		row: props.row,
		parentDoc: parentDoc?.value,
	});
}

function parse(s: string): number | string {
	return parseNumberText(props.field.fieldtype, s);
}

// Show raw value while focused and select-all so a fresh entry overwrites (Frappe's FormattedInput).
function onFocus() {
	focused.value = true;
	draft.value =
		props.allowEmpty && isEmpty(props.modelValue)
			? ""
			: String(numericValue(props.modelValue));
	nextTick(() => inputRef.value?.el?.select());
}

// Emit live value while typing so `doc` and conditional visibility stay reactive.
function onInput(v: string) {
	draft.value = v;
	emit("update:modelValue", parse(v));
}

// Commit on native `change` (blur/Enter, only when changed), parsing the raw string back.
function onChange(e: Event) {
	emit("change", parse((e.target as HTMLInputElement).value));
}
</script>
