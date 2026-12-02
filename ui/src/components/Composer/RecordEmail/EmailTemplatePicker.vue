<!-- Picks an Email Template for the record's doctype: a search over cards showing each one's subject and body, and Create when the app can make one. -->
<template>
	<Dialog v-model:open="open" :title="__('Email Templates')" size="4xl">
		<template #default>
			<div class="flex items-center gap-2">
				<TextInput
					v-model="search"
					class="w-full"
					type="text"
					:placeholder="__('Payment Reminder')"
				>
					<template #prefix>
						<span class="lucide-search size-4 text-ink-gray-4" aria-hidden="true" />
					</template>
				</TextInput>
				<Button
					v-if="creatable"
					:label="__('Create')"
					iconLeft="lucide-plus"
					data-email-template-create
					@click="emit('create')"
				/>
			</div>
			<div
				v-if="shown.length"
				class="mt-4 grid max-h-[560px] grid-cols-1 gap-2 overflow-y-auto sm:grid-cols-3"
			>
				<button
					v-for="template in shown"
					:key="template.name"
					type="button"
					class="flex h-56 flex-col gap-2 rounded-6 border border-outline-gray-2 p-3 text-start hover:bg-surface-gray-2"
					data-email-template
					@click="emit('apply', template.name)"
				>
					<span
						class="border-b border-outline-gray-2 pb-2 text-base font-semibold text-ink-gray-8"
					>
						{{ template.name }}
					</span>
					<span v-if="template.subject" class="text-sm text-ink-gray-5">
						{{ __("Subject: {0}", [template.subject]) }}
					</span>
					<!-- sanitizeHtml (DOMPurify) cleans the body before it renders -->
					<span
						class="prose prose-sm max-w-none flex-1 overflow-hidden !text-sm text-ink-gray-5"
						v-html="preview(template)"
					/>
				</button>
			</div>
			<div v-else class="mt-2 flex h-56 flex-col items-center justify-center">
				<div class="text-lg text-ink-gray-4">{{ __("No Templates Found") }}</div>
				<Button
					v-if="creatable"
					:label="__('Create New')"
					class="mt-4"
					data-email-template-create
					@click="emit('create')"
				/>
			</div>
		</template>
	</Dialog>
</template>

<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { Button, Dialog, TextInput } from "frappe-ui";
import { sanitizeHtml } from "../../../utils/sanitize";
import { translate as __ } from "../../../utils/translate";
import type { EmailTemplateOption } from "./emailTemplates";

const props = defineProps<{
	templates: EmailTemplateOption[];
	/** Shows Create, which emits `create`. */
	creatable?: boolean;
}>();
const emit = defineEmits<{ apply: [template: string]; create: [] }>();
const open = defineModel<boolean>("open", { default: false });

const search = ref("");
watch(open, (value) => value && (search.value = ""));

const shown = computed(() => {
	const text = search.value.trim().toLowerCase();
	return props.templates.filter((template) => template.name.toLowerCase().includes(text));
});

function preview(template: EmailTemplateOption) {
	return sanitizeHtml((template.use_html ? template.response_html : template.response) ?? "");
}
</script>
