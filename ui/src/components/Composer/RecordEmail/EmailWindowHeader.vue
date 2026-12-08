<!-- The writer's title bar: Email · the record, then its buttons. -->
<template>
	<div class="flex items-center gap-2 px-4 pb-1.5 pt-3" data-email-window-header>
		<span class="lucide-mail size-4 shrink-0 text-ink-gray-5" aria-hidden="true" />
		<span class="min-w-0 truncate text-base" data-email-window-title>
			<span class="font-medium text-ink-gray-8">{{ __("Email") }}</span>
			<span class="text-ink-gray-5"> · {{ title }}</span>
		</span>
		<div ref="buttons" class="ml-auto flex shrink-0">
			<Button
				v-if="hooks.openRecord && !onRecordPage"
				icon="lucide-external-link"
				variant="ghost"
				:label="__('Open record')"
				:tooltip="__('Open record')"
				data-email-open-record
				@click="hooks.openRecord(doctype, name)"
			/>
			<Button
				v-if="docked"
				icon="lucide-picture-in-picture-2"
				variant="ghost"
				:label="__('Pop out')"
				:tooltip="__('Pop out')"
				data-email-pop-out
				@click="move(popOutEmail)"
			/>
			<Button
				v-else-if="onRecordPage && !isPhone"
				icon="lucide-panel-bottom"
				variant="ghost"
				:label="__('Dock')"
				:tooltip="__('Dock')"
				data-email-dock-button
				@click="move(dockEmail)"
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
import { computed, inject, nextTick, useTemplateRef } from "vue";
import { Button } from "frappe-ui";
import { usePhone } from "../../../composables/usePhone";
import { translate as __ } from "../../../utils/translate";
import { dockEmail, hasEmailDock, popOutEmail } from "./emailStore";
import { EmailComposerHostKey } from "./hostOptions";

const props = defineProps<{ doctype: string; name: string; title: string; docked?: boolean }>();
const emit = defineEmits<{ minimize: [] }>();

const hooks = inject(EmailComposerHostKey, {});
const isPhone = usePhone();
const onRecordPage = computed(() => hasEmailDock(props.doctype, props.name));
const buttons = useTemplateRef<HTMLElement>("buttons");

// The button swaps and the window moves, so focus goes to the button that moves it back.
async function move(place: () => void) {
	place();
	await nextTick();
	buttons.value
		?.querySelector<HTMLElement>("[data-email-pop-out], [data-email-dock-button]")
		?.focus();
}
</script>
