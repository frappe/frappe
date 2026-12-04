<template>
	<div class="rounded-5 border border-outline-gray-2 bg-surface-base" data-story-list>
		<div
			class="grid grid-cols-[1fr_1.4fr_1fr] border-b border-outline-gray-2 px-4 py-2 text-sm text-ink-gray-5"
		>
			<span>Lead</span>
			<span>Email</span>
			<span>Phone</span>
		</div>
		<div
			v-for="lead in leads"
			:key="lead.name"
			class="grid grid-cols-[1fr_1.4fr_1fr] items-center border-b border-outline-gray-1 px-4 py-2.5 last:border-b-0"
			data-story-row
		>
			<Button
				variant="ghost"
				class="-ml-2 min-w-0 justify-self-start"
				:label="lead.lead_name"
				@click="opened = lead"
			/>
			<div class="flex min-w-0 items-center gap-2">
				<FieldActionButtons
					:field="EMAIL_FIELD"
					:value="lead.email_id"
					:record="{ doctype: 'Lead', name: lead.name, surface: 'list' }"
				/>
				<span class="truncate text-base text-ink-gray-8">{{ lead.email_id }}</span>
			</div>
			<div class="flex min-w-0 items-center gap-2">
				<FieldActionButtons
					:field="PHONE_FIELD"
					:value="lead.mobile_no"
					:record="{ doctype: 'Lead', name: lead.name, surface: 'list' }"
				/>
				<span class="truncate text-base text-ink-gray-8">{{ lead.mobile_no }}</span>
			</div>
		</div>
		<p v-if="lastSent" class="px-4 py-2 text-p-sm text-ink-gray-5">{{ lastSent }}</p>
	</div>
	<RecordPageEmail class="mt-4" :lead="opened" />
	<EmailComposerHost
		:subject="(doctype: string, doc: Record<string, any>) => `${doc.lead_name} × Acme`"
		:senders="senders"
		:signature="() => '<p></p><p class=&quot;signature&quot;>-- Ann, Acme sales</p>'"
		:user="() => ({ name: 'ann@example.com', full_name: 'Ann Lee' })"
		:openRecord="(doctype: string, name: string) => openPage(name)"
		:viewSent="(doctype: string, name: string) => (lastSent = `View ${doctype} ${name}`)"
		:onSent="onSent"
		:unsubscribed="unsubscribed"
		:createTemplate="(doctype: string) => (lastSent = `Create a template for ${doctype}`)"
	/>
</template>

<script setup lang="ts">
import { onBeforeUnmount, provide, ref } from "vue";
import { Button, getConfig, setConfig } from "frappe-ui";
import { FieldActionButtons, FieldActionsKey, isEmailField } from "../../Fields";
import type { FieldActions } from "../../Fields";
import { EmailComposerHost, openEmailAway } from "../index";
import type { EmailSent } from "../index";
import RecordPageEmail from "./RecordPageEmail.vue";

const EMAIL_FIELD = { fieldname: "email_id", fieldtype: "Data", options: "Email", label: "Email" };
const PHONE_FIELD = { fieldname: "mobile_no", fieldtype: "Phone", label: "Mobile" };

const senders = () => [
	{ email: "sales@example.com", label: "Sales" },
	{ email: "support@example.com", label: "Support" },
];

const leads = [
	{
		name: "CRM-LEAD-0001",
		lead_name: "Ada Lovelace",
		email_id: "ada@example.com",
		mobile_no: "+44 20 7946 0001",
	},
	{
		name: "CRM-LEAD-0002",
		lead_name: "Grace Hopper",
		email_id: "grace@example.com",
		mobile_no: "",
	},
	{
		name: "CRM-LEAD-0003",
		lead_name: "Alan Turing",
		email_id: "alan@example.com",
		mobile_no: "+44 20 7946 0003",
	},
];

const lastSent = ref("");
const opened = ref(leads[0]);

function openPage(name: string) {
	opened.value = leads.find((lead) => lead.name === name) ?? opened.value;
}

// Grace opted out of the leads' emails.
const unsubscribed = (_doctype: string, _name: string, emails: string[]) =>
	emails.filter((email) => email === "grace@example.com");

// Schedule send reads the site's zone; this fake site runs on the reader's clock.
if (!getConfig("systemTimezone"))
	setConfig("systemTimezone", Intl.DateTimeFormat().resolvedOptions().timeZone);

// The host's actions: Email on an email field, and Call on every Phone field, unavailable here.
const fieldActions: FieldActions = {
	for(field, value, record) {
		if (!record || typeof value !== "string") return [];
		if (field.fieldtype === "Phone")
			return [
				{
					label: "Call",
					icon: "lucide-phone",
					unavailable: "Calling is not set up",
					run: () => {},
				},
			];
		if (!isEmailField(field)) return [];
		return [
			{
				label: "Email",
				icon: "lucide-mail",
				run: () => openEmailAway(record.doctype, record.name, value),
			},
		];
	},
};
provide(FieldActionsKey, fieldActions);

function onSent(sent: EmailSent) {
	lastSent.value = sent.sendAfter
		? `Scheduled ${sent.communication} for ${sent.sendAfter}`
		: `Sent ${sent.communication} on ${sent.name}`;
}

// Fake server: the writer's requests answered from the rows above.
const TEMPLATES = [
	{
		name: "Follow up",
		subject: "Following up, {{ lead_name }}",
		response: "<p>Hi {{ lead_name }},</p><p>Following up on our chat last week.</p>",
	},
	{
		name: "Intro call",
		subject: "A quick call?",
		response: "<p>Hi {{ lead_name }},</p><p>Do you have 15 minutes this week?</p>",
	},
];
const answers: Record<string, (args: Record<string, any>) => unknown> = {
	"frappe.client.get": (args) => ({
		doctype: "Lead",
		...leads.find((lead) => lead.name === args.name),
	}),
	"frappe.desk.form.load.getdoctype": () => ({
		docs: [{ name: "Lead", title_field: "lead_name", fields: [], permissions: [] }],
	}),
	"frappe.client.get_list": () => TEMPLATES,
	"frappe.email.doctype.email_template.email_template.get_email_template": (args) => ({
		subject: `Following up, ${args.doc.lead_name}`,
		message: `<p>Hi ${args.doc.lead_name},</p><p>Following up on our chat last week.</p>`,
	}),
	"frappe.email.get_contact_list": () =>
		leads.map((lead) => ({ value: lead.email_id, description: lead.lead_name })),
	"frappe.core.doctype.communication.email.make": () => ({ name: "COMM-0042" }),
};
const realFetch = window.fetch;
window.fetch = async (input, init) => {
	const url = typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
	const method = /\/api\/method\/([\w.]+)/.exec(url)?.[1];
	if (!method || !answers[method]) return realFetch(input, init);
	const args = init?.body ? JSON.parse(String(init.body)) : {};
	return new Response(JSON.stringify({ message: answers[method](args) }), {
		headers: { "Content-Type": "application/json" },
	});
};
onBeforeUnmount(() => (window.fetch = realFetch));
</script>
