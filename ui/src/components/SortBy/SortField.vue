<!--
  One sort row's field: a Link-style input (frappe-ui Combobox in input mode). It shows
  the picked field's label; typing filters the field list under it. An input does not
  size to its text, so an invisible copy of the label sizes the grid column, and the
  Combobox (`contain: inline-size`) fills it. The copy's padding matches the trigger's
  (8px, then 8px gap + 16px chevron + 8px, and a 1px border each side).
-->
<template>
	<div class="grid min-w-0">
		<span
			aria-hidden="true"
			class="invisible col-start-1 row-start-1 whitespace-nowrap border border-transparent pe-8 ps-2 text-base"
		>
			{{ label || placeholder }}
		</span>
		<Combobox
			ref="combobox"
			v-model:open="open"
			class="col-start-1 row-start-1 w-full [contain:inline-size]"
			:modelValue="modelValue"
			:options="options"
			:placeholder="placeholder"
			:aria-label="__('Sort field')"
			@update:selectedOption="(option: unknown) => emit('pick', option)"
		/>
	</div>
</template>

<script setup lang="ts">
import { ref } from "vue";
import { Combobox } from "frappe-ui";
import { translate as __ } from "../../utils/translate";
import type { SortOption } from "./types";

defineProps<{
	modelValue: string | null;
	options: SortOption[];
	label?: string;
	placeholder?: string;
}>();

const emit = defineEmits<{ pick: [option: unknown] }>();

const open = defineModel<boolean>("open", { default: false });

const combobox = ref<{ focus: () => void } | null>(null);

defineExpose({ focus: () => combobox.value?.focus() });
</script>
