<!-- The writer window's title bar, as CRM's record composer draws it: Email · the record, then its buttons. -->
<template>
	<div class="flex items-center gap-2 px-4 pb-1.5 pt-3" data-email-window-header>
		<span class="lucide-mail size-4 shrink-0 text-ink-gray-5" aria-hidden="true" />
		<span class="min-w-0 truncate text-base" data-email-window-title>
			<span class="font-medium text-ink-gray-8">{{ __("Email") }}</span>
			<span class="text-ink-gray-5"> · {{ title }}</span>
		</span>
		<div class="ml-auto flex shrink-0">
			<Button
				v-if="hooks.openRecord"
				icon="lucide-external-link"
				variant="ghost"
				:label="__('Open record')"
				:tooltip="__('Open record')"
				data-email-open-record
				@click="hooks.openRecord(doctype, name)"
			/>
			<Button
				icon="lucide-minimize-2"
				variant="ghost"
				:label="__('Minimize')"
				:tooltip="__('Minimize')"
				data-email-minimize
				@click="emit('minimize')"
			/>
		</div>
	</div>
</template>

<script setup lang="ts">
import { inject } from "vue";
import { Button } from "frappe-ui";
import { translate as __ } from "../../../utils/translate";
import { EmailComposerHostKey } from "./hostOptions";

defineProps<{ doctype: string; name: string; title: string }>();
const emit = defineEmits<{ minimize: [] }>();

const hooks = inject(EmailComposerHostKey, {});
</script>
