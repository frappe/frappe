<template>
	<SliderRow
		:label="label"
		:min="min"
		:max="Math.max(max, field_width)"
		:model-value="size"
		@update:model-value="(v) => $emit('update:modelValue', v + 'px')"
	>
		<div class="pfb-size-value">
			<span class="pfb-insp-hint text-muted">{{ hint }}</span>
			<button
				v-if="modelValue"
				type="button"
				class="es-button"
				data-variant="ghost"
				data-size="xs"
				@click="$emit('update:modelValue', '')"
			>
				{{ __("Reset") }}
			</button>
		</div>
	</SliderRow>
</template>

<script setup>
import { computed, ref, watchPostEffect } from "vue";
import SliderRow from "./SliderRow.vue";
import { field_uid } from "../../utils";
import { useSelectedField } from "./useSelectedField";

const props = defineProps({
	label: { type: String, required: true },
	modelValue: { type: String, default: "" },
	fallback: { type: Number, default: 200 },
	min: { type: Number, default: 20 },
	max: { type: Number, default: 700 },
	placeholder: { type: String, default: "" },
});
defineEmits(["update:modelValue"]);

const { selected_field } = useSelectedField();
const field_width = ref(0);
const image_width = ref(0);
const size = computed(() => {
	const width = parseFloat(props.modelValue);
	return (
		(props.modelValue?.endsWith("px") && width) || image_width.value || width || props.fallback
	);
});
const hint = computed(
	() =>
		props.placeholder ||
		props.modelValue ||
		(image_width.value ? image_width.value + "px" : __("auto"))
);

watchPostEffect((onCleanup) => {
	const df = selected_field.value;
	field_width.value = image_width.value = 0;
	const field = df && document.querySelector(`[data-field-uid="${field_uid(df)}"]`);
	if (!field) return;
	const observer = new ResizeObserver(() => {
		field_width.value = field.clientWidth;
		image_width.value = field.querySelector("img")?.clientWidth || 0;
	});
	observer.observe(field);
	onCleanup(() => observer.disconnect());
});
</script>
