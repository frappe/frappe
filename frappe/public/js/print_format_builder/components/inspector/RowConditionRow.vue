<template>
	<TextRow
		stacked
		:label="__('Show row when')"
		:placeholder="__('e.g. row.qty > 0')"
		:model-value="modelValue"
		@update:model-value="(v) => $emit('update:modelValue', v)"
	>
		<p class="pfb-insp-hint text-muted">
			{{ __("Leave blank to show every row. Reference the row with") }}
			<code>row.fieldname</code>.
		</p>
	</TextRow>
</template>

<script setup>
import TextRow from "./TextRow.vue";

defineProps({ modelValue: { type: String, default: "" } });
defineEmits(["update:modelValue"]);
</script>
