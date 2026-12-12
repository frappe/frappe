<!-- A record page as an app lays it out: the feed with the docked email writer under it, and the side panel with Email. -->
<template>
	<div
		class="flex h-[640px] overflow-hidden rounded-5 border border-outline-gray-2 bg-surface-base"
		data-story-page
	>
		<div class="flex min-w-0 flex-1 flex-col">
			<div
				class="flex h-12 shrink-0 items-center gap-1 border-b border-outline-gray-2 px-5 text-lg"
			>
				<span class="text-ink-gray-5">Leads /</span>
				<span class="truncate font-medium text-ink-gray-9">{{ lead.lead_name }}</span>
			</div>
			<div class="flex shrink-0 gap-6 border-b border-outline-gray-2 px-5">
				<span
					v-for="tab in ['Activity', 'Emails', 'Details']"
					:key="tab"
					class="py-2.5 text-base"
					:class="
						tab === 'Activity'
							? 'border-b border-outline-gray-9 text-ink-gray-9'
							: 'text-ink-gray-5'
					"
				>
					{{ tab }}
				</span>
			</div>
			<div class="min-h-0 flex-1 overflow-y-auto px-5 py-3">
				<div
					v-for="item in feed"
					:key="item.text"
					class="flex items-baseline justify-between gap-4 py-2 text-base"
				>
					<span class="text-ink-gray-7">{{ item.text }}</span>
					<span class="shrink-0 text-sm text-ink-gray-5">{{ item.when }}</span>
				</div>
			</div>
			<!-- The feed scrolls above the dock; a tall writer scrolls inside it. -->
			<div class="flex max-h-[75%] min-h-0 shrink-0 flex-col px-5 pb-3">
				<RecordEmailDock class="mx-auto w-full max-w-3xl" doctype="Lead" :name="lead.name">
					<template #pill-actions>
						<Button
							icon="lucide-message-square"
							variant="ghost"
							size="sm"
							class="shrink-0"
							label="Add a comment"
							tooltip="Add a comment"
							data-story-add-comment
							@click="toast.info('The page opens its own comment writer here.')"
						/>
					</template>
				</RecordEmailDock>
			</div>
		</div>
		<aside class="w-80 shrink-0 border-l border-outline-gray-2 max-sm:hidden">
			<div class="flex gap-3 border-b border-outline-gray-2 p-4">
				<Avatar :label="lead.lead_name" size="3xl" shape="square" />
				<div class="flex min-w-0 flex-col gap-2">
					<span class="truncate text-xl font-semibold text-ink-gray-9">
						{{ lead.lead_name }}
					</span>
					<Button
						class="self-start"
						icon-left="lucide-mail"
						:label="hasEmailDraft('Lead', lead.name) ? 'Open email draft' : 'Email'"
						data-story-email
						@click="openEmail('Lead', lead.name, { to: lead.email_id })"
					/>
				</div>
			</div>
			<div class="flex flex-col gap-3 p-4 text-base">
				<div v-for="row in details" :key="row.label" class="flex gap-4">
					<span class="w-24 shrink-0 text-ink-gray-5">{{ row.label }}</span>
					<span class="truncate text-ink-gray-8">{{ row.value }}</span>
				</div>
			</div>
		</aside>
	</div>
</template>

<script setup lang="ts">
import { computed } from "vue";
import { Avatar, Button, toast } from "frappe-ui";
import { hasEmailDraft, openEmail, RecordEmailDock } from "../index";

const props = defineProps<{
	lead: { name: string; lead_name: string; email_id: string; mobile_no: string };
}>();

const feed = [
	{ text: "You created this lead", when: "6 days ago" },
	{ text: "Ann changed the status to Contacted", when: "5 days ago" },
	{ text: "Ann sent an email: Intro call", when: "4 days ago" },
	{ text: "Ann added a note", when: "2 days ago" },
	{ text: "You changed the status to Qualified", when: "1 day ago" },
];

const details = computed(() => [
	{ label: "Name", value: props.lead.lead_name },
	{ label: "Email", value: props.lead.email_id },
	{ label: "Mobile", value: props.lead.mobile_no || "-" },
	{ label: "Status", value: "Qualified" },
]);
</script>
