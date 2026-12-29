<!--
  A side panel row's Select. Below 640px wide its choices open in a bottom sheet titled by the
  row's label; wider, the list opens over the row. Narrow the preview to a phone width (390px).
-->
<template>
	<div class="flex max-w-md flex-col gap-2 p-4">
		<SidePanelField label="Status">
			<SelectField v-model="doc.status" :field="status" panel />
		</SidePanelField>
		<SidePanelField label="Priority" required>
			<SelectField v-model="doc.priority" :field="priority" panel />
		</SidePanelField>
		<pre class="text-xs text-ink-gray-6">{{ doc }}</pre>
	</div>
</template>

<script setup lang="ts">
import { reactive } from "vue";
import SidePanelField from "../../SidePanel/SidePanelField.vue";
import SelectField from "../SelectField.vue";
import type { FieldMeta } from "../types";

const doc = reactive({ status: "Open", priority: "Medium" });

const status: FieldMeta = {
	fieldname: "status",
	fieldtype: "Select",
	options: "\nOpen\nReplied\nClosed",
	placeholder: "Add Status...",
};
const priority: FieldMeta = {
	fieldname: "priority",
	fieldtype: "Select",
	options: "Low\nMedium\nHigh",
	reqd: 1,
};
</script>
