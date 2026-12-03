<template>
	<section class="flex flex-col gap-3 rounded-5 border border-outline-gray-2 p-3">
		<div class="flex flex-col gap-1">
			<h4 class="text-p-base-medium text-ink-gray-8">
				{{ __("Your Google Workspace admin must allow Frappe first") }}
			</h4>
			<p class="text-p-base text-ink-gray-6">
				{{ __("A one-time step. Send these to your admin, or do them yourself.") }}
			</p>
		</div>
		<ol>
			<li v-for="(step, i) in stepItems" :key="i" class="relative flex gap-3 pb-5 last:pb-0">
				<span
					v-if="i < stepItems.length - 1"
					class="absolute bottom-0 left-3 top-7 w-px -translate-x-1/2 bg-surface-gray-3"
					aria-hidden="true"
				/>
				<span
					class="relative flex size-6 shrink-0 items-center justify-center rounded-full bg-surface-gray-2 text-sm text-ink-gray-7"
					aria-hidden="true"
				>
					{{ i + 1 }}
				</span>
				<div class="flex min-w-0 flex-1 flex-col gap-1 pt-0.5">
					<span class="text-p-base-medium text-ink-gray-8">{{ step.title }}</span>
					<p class="text-p-sm text-ink-gray-6">{{ step.description }}</p>
					<Button
						v-if="step.link"
						class="mt-1 self-start"
						variant="outline"
						:href="step.link"
						icon-right="lucide-arrow-up-right"
						:label="__('Open Google Admin console')"
					/>
					<div
						v-if="step.clientId"
						class="mt-1 flex items-center gap-1 rounded-4 bg-surface-gray-2 py-1 pl-2 pr-1"
					>
						<code class="min-w-0 flex-1 truncate text-sm text-ink-gray-8">
							{{ step.clientId }}
						</code>
						<Button
							variant="ghost"
							size="sm"
							icon="lucide-copy"
							:tooltip="__('Copy client ID')"
							:aria-label="__('Copy client ID')"
							@click="copyText(step.clientId, __('Client ID copied'))"
						/>
					</div>
				</div>
			</li>
		</ol>
		<slot>
			<Button
				variant="outline"
				icon-left="lucide-copy"
				:label="__('Copy steps for your admin')"
				@click="copyText(adminRequest(clientId), __('Steps copied'))"
			/>
		</slot>
	</section>
</template>

<script setup lang="ts">
import { useClipboard } from "@vueuse/core";
import { Button, toast } from "frappe-ui";
import { computed } from "vue";
import { translate as __ } from "../../utils/translate";
import { adminRequest, adminSteps } from "./google";

const props = defineProps<{
	/** For a Google Workspace admin to allow; none when Frappe Cloud didn't send it. */
	clientId?: string | null;
}>();

const stepItems = computed(() => adminSteps(props.clientId));

/** `legacy` copies on http sites too, where the browser has no Clipboard API. */
const { copy } = useClipboard({ legacy: true });
async function copyText(text: string, done: string) {
	try {
		await copy(text);
		toast.success(done);
	} catch {
		toast.error(__("Couldn't copy. Select the text and copy it yourself."));
	}
}
</script>
