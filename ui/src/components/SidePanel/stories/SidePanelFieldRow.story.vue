<template>
	<div class="flex flex-wrap items-start gap-6">
		<div
			v-for="part in parts"
			:key="part.label"
			class="w-[352px] border-l border-outline-gray-1 bg-surface-base"
		>
			<SidePanelSection v-model:open="open[part.label]" :label="part.label">
				<SidePanelFieldRow
					v-for="field in part.fields"
					:key="field.fieldname"
					:field="field"
					:record="{ doctype: 'CRM Deal', name: 'CRM-DEAL-0001' }"
					:summary-opens-details="(fieldname) => fieldname === 'settings'"
					@expand="(f) => (expanded = f.label ?? '')"
				/>
			</SidePanelSection>
		</div>
		<p class="w-full text-sm text-ink-gray-5">
			Last commit: {{ committed || "none" }} · Opened on Details: {{ expanded || "none" }}
		</p>
	</div>
</template>

<script setup lang="ts">
import { provide, reactive, ref } from "vue";
import { CommitKey, DocKey, UpdateKey } from "../../FormLayout/types";
import type { FieldNode } from "../../FormLayout/types";
import { FieldErrorsKey, RecordLinkKey } from "../../Fields/types";
import SidePanelFieldRow from "../SidePanelFieldRow.vue";
import SidePanelSection from "../SidePanelSection.vue";

const doc = ref<Record<string, any>>({
	doctype: "CRM Deal",
	name: "CRM-DEAL-0001",
	organization: "Flash Technologies",
	email: "jane@flash.com",
	website: "https://flash.com",
	mobile: "+91 98765 43210",
	employees: 25,
	probability: 60,
	annual_revenue: 750000,
	rating: 0.6,
	industry: "Technology",
	owner_user: "Administrator",
	reference_doctype: "User",
	reference_name: "Guest",
	closing: "2026-12-24",
	follow_up: "2026-12-10 10:30:00",
	call_at: "16:00:00",
	duration: 5400,
	qualified: 1,
	color: "#2563eb",
	next_step: "Send the revised quote after the pricing call on Thursday.\nThen book the demo.",
	notes: "<p>Champion is <b>Jane</b>. Budget approved for Q1.</p>",
	brief: "## Brief\n- Pilot for 20 seats",
	settings: '{\n  "seats": 20\n}',
	secret: "hunter2",
	discount: -5,
	logo: "/assets/frappe/images/frappe-framework-logo.svg",
	attachment: "/files/quote.pdf",
	location: "",
	source: "",
});

const parts: { label: string; fields: FieldNode[] }[] = [
	{
		label: "Text and numbers",
		fields: [
			{ fieldname: "organization", fieldtype: "Data", label: "Organization", reqd: true },
			{ fieldname: "email", fieldtype: "Data", label: "Email", options: "Email" },
			{ fieldname: "website", fieldtype: "Data", label: "Website", options: "URL" },
			{ fieldname: "mobile", fieldtype: "Phone", label: "Mobile" },
			{ fieldname: "employees", fieldtype: "Int", label: "Employees" },
			{
				fieldname: "probability",
				fieldtype: "Percent",
				label: "Probability",
				description: "The chance this deal closes, from <b>0</b> to <b>100</b>.",
			},
			{ fieldname: "annual_revenue", fieldtype: "Currency", label: "Annual Revenue" },
			{
				fieldname: "discount",
				fieldtype: "Float",
				label: "Discount",
				description: "Percent off the list price.",
			},
			{ fieldname: "secret", fieldtype: "Password", label: "Password" },
			{ fieldname: "next_step", fieldtype: "Small Text", label: "Next Step" },
			{ fieldname: "lost_reason", fieldtype: "Data", label: "Lost Reason", readOnly: true },
		],
	},
	{
		label: "Pickers",
		fields: [
			{
				fieldname: "industry",
				fieldtype: "Select",
				label: "Industry",
				options: "Technology\nFinancial Services\nAdvertising\nHealthcare",
			},
			{
				fieldname: "source",
				fieldtype: "Autocomplete",
				label: "Source",
				options: "Web\nCall\nReferral",
			},
			{ fieldname: "owner_user", fieldtype: "Link", label: "Deal Owner", options: "User" },
			{
				fieldname: "reference_doctype",
				fieldtype: "Link",
				label: "Reference Type",
				options: "DocType",
			},
			{
				fieldname: "reference_name",
				fieldtype: "Dynamic Link",
				label: "Reference",
				options: "reference_doctype",
			},
			{ fieldname: "closing", fieldtype: "Date", label: "Expected Closing" },
			{ fieldname: "follow_up", fieldtype: "Datetime", label: "Follow Up" },
			{ fieldname: "call_at", fieldtype: "Time", label: "Call At" },
			{ fieldname: "duration", fieldtype: "Duration", label: "Call Length" },
		],
	},
	{
		label: "In place and rich",
		fields: [
			{ fieldname: "qualified", fieldtype: "Check", label: "Qualified" },
			{ fieldname: "rating", fieldtype: "Rating", label: "Rating" },
			{ fieldname: "color", fieldtype: "Color", label: "Colour" },
			{ fieldname: "attachment", fieldtype: "Attach", label: "Quote" },
			{ fieldname: "logo", fieldtype: "Attach Image", label: "Logo" },
			{ fieldname: "picture", fieldtype: "Image", label: "Picture", options: "logo" },
			{ fieldname: "location", fieldtype: "Geolocation", label: "Location" },
			{ fieldname: "notes", fieldtype: "Text Editor", label: "Notes" },
			{ fieldname: "brief", fieldtype: "Markdown Editor", label: "Brief" },
			{ fieldname: "settings", fieldtype: "JSON", label: "Settings" },
			{ fieldname: "code", fieldtype: "Code", label: "Snippet", options: "JavaScript" },
		],
	},
];

const open = reactive<Record<string, boolean>>(
	Object.fromEntries(parts.map((part) => [part.label, true]))
);
const committed = ref("");
const expanded = ref("");
const errors = ref({ discount: "Discount cannot be negative" });

provide(DocKey, doc);
provide(UpdateKey, (fieldname: string, value: unknown) => {
	doc.value[fieldname] = value;
	delete (errors.value as Record<string, string>)[fieldname];
});
provide(CommitKey, {
	pending: () => {},
	commit: (fieldname: string, value: unknown) => (committed.value = `${fieldname} = ${value}`),
	discard: () => {},
	rowChanged: () => {},
});
provide(FieldErrorsKey, errors);
provide(RecordLinkKey, {
	href: (doctype: string, name: string) => `/app/${doctype.toLowerCase()}/${name}`,
	open: (doctype: string, name: string) => (expanded.value = `${doctype} ${name}`),
});
</script>
