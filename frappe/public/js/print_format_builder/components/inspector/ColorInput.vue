<template>
	<div class="pfb-insp-color-input">
		<div ref="host" @input="refusal = ''"></div>
		<div v-if="refusal" class="pfb-insp-hint pfb-insp-color-refusal" role="alert">
			{{ refusal }}
		</div>
	</div>
</template>

<script setup>
import { inject, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { mountColorControl, show_color } from "./useColorControl";

const props = defineProps({
	modelValue: { type: String, default: "" },
	placeholder: { type: String, default: "" },
	fieldname: { type: String, default: "color" },
});
const emit = defineEmits(["update:modelValue"]);

const { selected_field, selected_section } = inject("$store");
const host = ref(null);
const refusal = ref("");
let control = null;

onMounted(() => {
	control = mountColorControl(host.value, {
		value: props.modelValue || "",
		placeholder: props.placeholder || __("Default"),
		fieldname: props.fieldname,
		onChange(value) {
			if ((props.modelValue ?? "") === value) return;
			refusal.value = "";
			emit("update:modelValue", value);
		},
		onRefuse(text) {
			show_color(control, props.modelValue);
			refusal.value = __(
				"{0} is not a color. Use a name like blue or a code like #1a5fb4.",
				[text]
			);
		},
	});
});

function move_refusal_to_alert() {
	if (!refusal.value) return;
	frappe.show_alert({
		message: frappe.utils.escape_html(refusal.value),
		indicator: "orange",
	});
	refusal.value = "";
}
watch([selected_field, selected_section], move_refusal_to_alert);
onBeforeUnmount(move_refusal_to_alert);

watch(
	() => props.modelValue,
	(value) => {
		if (control && (control.get_value() || "") !== (value || "")) show_color(control, value);
	}
);
</script>

<style scoped>
.pfb-insp-color-input {
	flex: 1;
	min-width: 0;
}
.pfb-insp-color-input :deep(.form-group) {
	margin-bottom: 0;
}
.pfb-insp-color-refusal {
	padding-top: var(--spacing);
	color: var(--ink-red-7);
	overflow-wrap: anywhere;
}
</style>
