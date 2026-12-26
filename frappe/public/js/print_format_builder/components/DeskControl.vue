<template>
	<div ref="host"></div>
</template>

<script setup>
import { onMounted, ref, watch } from "vue";

const props = defineProps({
	df: { type: Object, required: true },
	modelValue: { type: [String, Array], default: "" },
});
const emit = defineEmits(["update:modelValue"]);

const host = ref(null);
let control = null;

onMounted(() => {
	control = frappe.ui.form.make_control({
		parent: host.value,
		df: { ...props.df, change: on_change },
		render_input: true,
		only_input: true,
		with_link_btn: !!props.df.with_link_btn,
	});
	control.set_input(props.modelValue || "");
});

function on_change() {
	const refused = control.value == null;
	if (refused) control.set_input(props.modelValue || "");
	else emit("update:modelValue", control.get_value() || "");
}

watch(
	() => props.modelValue,
	(value) => {
		if (control && (control.get_value() || "") !== (value || ""))
			control.set_input(value || "");
	}
);
</script>

<style scoped>
:deep(.form-group),
:deep(.form-group.frappe-control:last-child) {
	margin-bottom: 0;
}
</style>
