<template>
	<section class="flex flex-col gap-4 rounded-6 border border-outline-gray-2 p-5">
		<div class="flex items-start gap-3">
			<div class="flex min-w-0 flex-1 flex-col gap-1">
				<h4 class="text-base-semibold text-ink-gray-9">
					{{ __("Your Google admin approves Frappe once") }}
				</h4>
				<p class="text-p-sm text-ink-gray-6">
					{{
						__(
							"Google checks apps that read Gmail with your Workspace admin. Until they approve Frappe, Google shows this screen when you sign in. It takes about two minutes."
						)
					}}
				</p>
			</div>
			<Button
				class="-mt-1"
				variant="ghost"
				icon="lucide-copy"
				:tooltip="__('Copy steps for your admin')"
				:aria-label="__('Copy steps for your admin')"
				@click="copyText(adminRequest(clientId), __('Steps copied'))"
			/>
		</div>
		<figure
			class="rounded-5 bg-surface-gray-1 p-4"
			:aria-label="__('Preview of Google\'s unverified app screen')"
		>
			<div
				class="mx-auto flex max-w-72 flex-col gap-1 rounded-4 bg-surface-base p-4 shadow-sm"
				aria-hidden="true"
			>
				<span class="lucide-triangle-alert size-6 text-ink-red-4" />
				<p class="mt-1 text-base-medium text-ink-gray-9">
					{{ __("Google hasn't verified this app") }}
				</p>
				<p class="text-p-xs text-ink-gray-5">
					{{
						__(
							"The app is requesting access to sensitive info in your Google Account…"
						)
					}}
				</p>
				<p class="mt-2 flex items-center justify-between">
					<span class="text-xs text-ink-gray-5 underline">{{ __("Advanced") }}</span>
					<span
						class="rounded-4 bg-surface-blue-6 px-2.5 py-1 text-xs font-medium uppercase text-ink-base"
					>
						{{ __("Back to safety") }}
					</span>
				</p>
			</div>
		</figure>
	</section>
</template>

<script setup lang="ts">
import { Button } from "frappe-ui";
import { translate as __ } from "../../utils/translate";
import { adminRequest, copyText } from "./google";

defineProps<{
	/** For a Google Workspace admin to allow; none when Frappe Cloud didn't send it. */
	clientId?: string | null;
}>();
</script>
