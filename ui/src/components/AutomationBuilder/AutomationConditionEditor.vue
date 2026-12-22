<template>
	<div class="space-y-2">
		<div class="flex items-center justify-between gap-2">
			<div class="flex items-center gap-1">
				<label class="block text-base text-ink-gray-5">{{ label }}</label>
				<Tooltip v-if="info" :text="info">
					<InfoIcon class="size-3.5 text-ink-gray-5" />
				</Tooltip>
			</div>
			<TabButtons v-model="mode" :options="modes" />
		</div>

		<WorkflowFilters
			v-if="mode === 'filters'"
			:model-value="filters"
			:doctype="doctype"
			:label="''"
			:operators-for-field="expressionOperators"
			@update:model-value="setFilters"
		/>
		<CodeEditorField
			v-else
			:class="{ 'code-outline': variant === 'outline' }"
			:field="codeField"
			:model-value="modelValue || ''"
			@update:model-value="$emit('update:modelValue', $event)"
		/>

		<p v-if="mode !== 'expression'" class="text-xs text-ink-gray-5">
			{{ __("All filters must match.") }}
		</p>
		<p v-else-if="canUseFilters" class="text-xs text-ink-gray-5">
			{{ __("Python, evaluated against doc, target and context.") }}
		</p>
		<p v-else class="text-xs text-ink-gray-5">
			{{ __("Not something filters can express. Edit it below.") }}
		</p>
	</div>
</template>

<script setup lang="ts">
import { translate as __ } from "../../utils/translate";
import { useDoctypeMeta } from "../../composables/useDoctypeMeta";
import WorkflowFilters from "./AutomationFilters.vue";
import { expressionOperators, isFilterExpression, toExpression, toFilters } from "./conditions";
import InfoIcon from "~icons/lucide/info";
import { TabButtons, Tooltip } from "frappe-ui";
import { computed, defineAsyncComponent, ref, watch } from "vue";

const CodeEditorField = defineAsyncComponent(() => import("../Fields/CodeEditorField.vue"));

const props = defineProps({
	modelValue: { type: String, default: "" },
	doctype: { type: String, default: "" },
	scope: {
		type: String,
		default: "doc",
		validator: (value) => ["doc", "target"].includes(value),
	},
	variant: { type: String, default: "subtle" },
	label: { type: String, default: () => __("Condition") },
	placeholder: { type: String, default: "" },
	info: { type: String, default: "" },
});

const emit = defineEmits(["update:modelValue"]);
const { meta } = useDoctypeMeta(() => props.doctype);

const codeField = computed(() => ({
	fieldname: "condition",
	fieldtype: "Code",
	options: "Python",
	label: "",
	placeholder: props.placeholder,
}));

const modes = computed(() => [
	{ label: __("Filters"), value: "filters", disabled: !canUseFilters.value },
	{ label: __("Expression"), value: "expression" },
]);

/** Start on whichever mode can actually show what is stored. */
const mode = ref(isFilterExpression(props.modelValue, props.scope) ? "filters" : "expression");

const canUseFilters = computed(() =>
	isFilterExpression(props.modelValue, props.scope, meta.value?.fields || [])
);
const filters = computed(() => toFilters(props.modelValue, props.scope) || []);

// Selecting another step, or hand-editing past what filters can express, re-picks the mode.
watch(canUseFilters, (supported) => {
	if (!supported) mode.value = "expression";
});

function setFilters(value) {
	const rows = typeof value === "string" ? JSON.parse(value || "[]") : value;
	// The DocType's fieldtypes decide which values stay unquoted.
	emit("update:modelValue", toExpression(rows, meta.value?.fields || [], props.scope));
}
</script>

<style scoped>
.code-outline {
	--code-bg: var(--surface-base);
	--code-border: var(--outline-gray-2);
}
</style>
