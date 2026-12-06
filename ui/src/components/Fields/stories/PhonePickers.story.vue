<!--
  Each picker in phone mode: below 640px wide every one opens a bottom sheet, on a form and in a
  side panel row. Narrow the preview to a phone width (390px) to see them; wider, the same fields
  open their popovers. The Link searches `User` on the site; its second field shows `groups` as
  sheet sections.
-->
<template>
	<div class="flex max-w-md flex-col gap-5 p-4">
		<component
			:is="entry.component"
			v-for="entry in pickers"
			:key="entry.field.fieldname"
			v-model="doc[entry.field.fieldname]"
			:field="entry.field"
		/>
		<FieldBox class="flex items-center gap-2 px-2">
			<span class="w-28 shrink-0 text-sm text-ink-gray-5">Panel Select</span>
			<SelectField v-model="doc.status" :field="pickers[2].field" panel />
		</FieldBox>
		<pre class="text-xs text-ink-gray-6">{{ doc }}</pre>
	</div>
</template>

<script setup lang="ts">
import { provide, ref } from "vue";
import type { Component } from "vue";
import AutocompleteField from "../AutocompleteField.vue";
import DynamicLinkField from "../DynamicLinkField.vue";
import FieldBox from "../FieldBox.vue";
import LinkField from "../LinkField.vue";
import SelectField from "../SelectField.vue";
import TableMultiSelectField from "../TableMultiSelectField.vue";
import { DocKey } from "../types";
import type { FieldMeta } from "../types";

const doc = ref<Record<string, any>>({
	owner: "Administrator",
	reviewer: null,
	status: "Open",
	city: null,
	reference_doctype: "User",
	reference_name: null,
	users: [],
});

provide(DocKey, doc);

const pickers: { component: Component; field: FieldMeta }[] = [
	{
		component: LinkField,
		field: { fieldname: "owner", fieldtype: "Link", label: "Owner", options: "User" },
	},
	{
		component: LinkField,
		field: {
			fieldname: "reviewer",
			fieldtype: "Link",
			label: "Reviewer (groups)",
			options: "User",
			groups: [
				{ label: "Website users", filters: { user_type: "Website User" } },
				{ label: "Everyone else" },
			],
		},
	},
	{
		component: SelectField,
		field: {
			fieldname: "status",
			fieldtype: "Select",
			label: "Status",
			options: "\nOpen\nClosed",
		},
	},
	{
		component: AutocompleteField,
		field: {
			fieldname: "city",
			fieldtype: "Autocomplete",
			label: "City (search past 12 choices)",
			options: Array.from({ length: 15 }, (_, index) => `City ${index + 1}`).join("\n"),
		},
	},
	{
		component: DynamicLinkField,
		field: {
			fieldname: "reference_name",
			fieldtype: "Dynamic Link",
			label: "Reference",
			options: "reference_doctype",
		},
	},
	{
		component: TableMultiSelectField,
		field: {
			fieldname: "users",
			fieldtype: "Table MultiSelect",
			label: "Users",
			childFields: [{ fieldname: "user", fieldtype: "Link", options: "User" }],
		},
	},
];
</script>
