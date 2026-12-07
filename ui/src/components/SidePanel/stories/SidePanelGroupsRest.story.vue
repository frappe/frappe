<template>
	<div class="flex flex-wrap items-start gap-6">
		<div class="w-[352px] border-l border-outline-gray-1 bg-surface-base">
			<SidePanelSection v-model:open="open.links" label="Link sections">
				<SidePanelFieldRow v-for="field in links" :key="field.fieldname" :field="field" />
			</SidePanelSection>
		</div>
		<div class="w-[352px] border-l border-outline-gray-1 bg-surface-base">
			<SidePanelSection v-model:open="open.rest" label="Rest slot">
				<SidePanelFieldRow :field="owner">
					<template #rest="{ value }">
						<span class="flex min-w-0 items-center gap-1.5 text-base text-ink-gray-8">
							<span class="relative shrink-0">
								<Avatar size="sm" :label="String(value)" />
								<span
									class="absolute -bottom-0.5 -end-0.5 size-2 rounded-full bg-surface-green-3 ring-2 ring-surface-base"
								/>
							</span>
							<span class="truncate">{{ value }}</span>
						</span>
					</template>
				</SidePanelFieldRow>
				<SidePanelFieldRow :field="status">
					<template #rest="{ value }">
						<span
							class="flex min-w-0 flex-1 items-center gap-1.5 text-base text-ink-gray-8"
						>
							<span class="size-2 shrink-0 rounded-full bg-surface-blue-3" />
							<span class="truncate">{{ value }}</span>
							<span class="lucide-chevron-down ms-auto size-4 text-ink-gray-5" />
						</span>
					</template>
				</SidePanelFieldRow>
				<SidePanelFieldRow :field="plainOwner" />
			</SidePanelSection>
		</div>
		<p class="w-full text-sm text-ink-gray-5">Last commit: {{ committed || "none" }}</p>
	</div>
</template>

<script setup lang="ts">
import { provide, reactive, ref } from "vue";
import { Avatar } from "frappe-ui";
import { CommitKey, DocKey, UpdateKey } from "../../FormLayout/types";
import type { FieldNode } from "../../FormLayout/types";
import SidePanelFieldRow from "../SidePanelFieldRow.vue";
import SidePanelSection from "../SidePanelSection.vue";

const doc = ref<Record<string, any>>({
	doctype: "CRM Deal",
	name: "CRM-DEAL-0001",
	contact: "",
	reviewer: "",
	plain_contact: "",
	deal_owner: "Administrator",
	status: "Qualification",
	plain_owner: "Administrator",
});

// Two sections, then three: the last one, with no filters, lists everyone else.
const links: FieldNode[] = [
	{
		fieldname: "contact",
		fieldtype: "Link",
		label: "Contact",
		options: "Contact",
		groups: [
			{ label: "Contacts at Harbor Health", filters: { company_name: "Harbor Health" } },
			{ label: "Other contacts" },
		],
	},
	{
		fieldname: "reviewer",
		fieldtype: "Link",
		label: "Reviewer",
		options: "Contact",
		groups: [
			{ label: "Contacts at Juniper Labs", filters: { company_name: "Juniper Labs" } },
			{ label: "Contacts at Granite Works", filters: { company_name: "Granite Works" } },
			{ label: "Other contacts" },
		],
	},
	{ fieldname: "plain_contact", fieldtype: "Link", label: "No sections", options: "Contact" },
];

const owner: FieldNode = {
	fieldname: "deal_owner",
	fieldtype: "Link",
	label: "Deal Owner",
	options: "User",
};
const status: FieldNode = {
	fieldname: "status",
	fieldtype: "Select",
	label: "Status",
	options: "Qualification\nDemo/Making\nProposal/Quotation\nNegotiation",
};
const plainOwner: FieldNode = {
	fieldname: "plain_owner",
	fieldtype: "Link",
	label: "No slot",
	options: "User",
};

const open = reactive({ links: true, rest: true });
const committed = ref("");

provide(DocKey, doc);
provide(UpdateKey, (fieldname: string, value: unknown) => (doc.value[fieldname] = value));
provide(CommitKey, {
	pending: () => {},
	commit: (fieldname: string, value: unknown) => (committed.value = `${fieldname} = ${value}`),
	discard: () => {},
	rowChanged: () => {},
});
</script>
