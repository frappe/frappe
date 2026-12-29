<template>
	<div
		v-if="df.label && df.show_label !== 'hide'"
		class="label"
		:class="{ 'label--no-colon': df.hide_colon }"
		:style="df.label_color ? { color: df.label_color } : {}"
	>
		<span class="label-text">{{ df.label }}</span>
	</div>
	<div v-if="target_type === 'Attach Image' && value" class="value">
		<img :style="{ maxWidth: '100%', width: df.width || '100%' }" :src="value" />
	</div>
	<div v-else-if="target_type === 'Signature' && value" class="value">
		<img :src="value" />
	</div>
	<div
		v-else
		class="value"
		:class="{ 'text-muted': !display_html }"
		:style="df.value_color ? { color: df.value_color } : {}"
	>
		<span v-if="display_html" v-html="display_html"></span>
		<template v-else>{{ placeholder }}</template>
	</div>
</template>

<script setup>
import { computed, inject, ref, watch, watchEffect } from "vue";
import { useDoctypeFields } from "../../composables/useDoctypeFields";
import { format_linked_value, linked_target } from "../../composables/linkedValues";
import { sanitize_html } from "../../utils";

const props = defineProps(["df"]);
const store = inject("$store");

let value = ref("");
let placeholder = computed(() =>
	store.preview_doc.value ? "" : props.df.link_path || __("No linked field set")
);

let link_options = computed(() => {
	const link_fieldname = (props.df.link_path || "").split(".")[0];
	return (store.meta.value?.fields || []).find(
		(f) => f.fieldname === link_fieldname && f.fieldtype === "Link"
	)?.options;
});
let target_fields = useDoctypeFields(link_options);
let target_type = computed(() => {
	const target = (props.df.link_path || "").split(".")[1];
	return target_fields.value.find((f) => f.fieldname === target)?.fieldtype;
});
let display_html = computed(() => {
	const doc = store.preview_doc.value;
	const target = linked_target(props.df, store.meta.value, doc);
	if (!target || value.value === "") return "";
	if (target_type.value === "Check") {
		return value.value ? __("Yes") : props.df.show_empty ? __("No") : "";
	}
	return sanitize_html(format_linked_value(value.value, target, doc));
});

const cache = {};
let pending_key = null;
watch(
	() => store.preview_doc.value?.name,
	() => Object.keys(cache).forEach((k) => delete cache[k])
);

watchEffect(() => {
	value.value = "";
	pending_key = null;
	const target = linked_target(props.df, store.meta.value, store.preview_doc.value);
	if (!target || !target_fields.value.some((f) => f.fieldname === target.fieldname)) return;
	const { key, fieldname: target_fieldname } = target;
	pending_key = key;
	cache[key] ??= frappe.db
		.get_value(target.doctype, target.name, target_fieldname)
		.then((r) => r?.message?.[target_fieldname] ?? "")
		.catch(() => {
			delete cache[key];
			return "";
		});
	cache[key].then((v) => {
		store.linked_values.value[key] = v;
		if (pending_key === key) value.value = v;
	});
});
</script>
