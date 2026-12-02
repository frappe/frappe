<template>
	<section class="overflow-hidden rounded-6 border border-outline-gray-2">
		<figure
			class="flex flex-col items-center gap-2.5 border-b border-outline-gray-1 bg-surface-gray-1 px-4 pb-3 pt-5"
		>
			<div
				class="w-full max-w-64 rounded-6 border border-outline-gray-2 bg-surface-base p-3.5 shadow-lg"
				aria-hidden="true"
			>
				<p class="text-base-medium text-ink-gray-9">
					{{ __("Generated app password") }}
				</p>
				<p class="mt-1.5 text-xs text-ink-gray-6">
					{{ __("Your app password for your device") }}
				</p>
				<div
					class="mt-1 flex h-10 items-center justify-center gap-1.5 rounded-4 border border-outline-gray-2 bg-surface-gray-2 text-base-semibold tracking-wide"
				>
					<span class="text-ink-gray-9">uhqi</span>
					<span class="text-ink-gray-4">****</span>
					<span class="text-ink-gray-4">****</span>
					<span class="text-ink-gray-9">ezzy</span>
				</div>
				<div class="mt-2.5 flex flex-col gap-1">
					<span class="h-1 w-16 rounded-full bg-surface-gray-3" />
					<span class="h-1 w-full rounded-full bg-surface-gray-2" />
					<span class="h-1 w-4/5 rounded-full bg-surface-gray-2" />
				</div>
			</div>
			<figcaption class="flex items-center gap-1.5 text-xs text-ink-gray-6">
				<span class="lucide-arrow-up size-3" aria-hidden="true" />
				{{ __("Google shows a screen like this. Copy the 16 letters.") }}
			</figcaption>
		</figure>
		<div class="flex flex-col gap-1.5 px-5 py-4">
			<h4 class="text-base-semibold text-ink-gray-9">{{ __("Use an app password") }}</h4>
			<p class="text-p-sm text-ink-gray-6">
				{{
					__(
						"Turn on 2-Step Verification, create an app password in your Google Account, then paste it on the next screen."
					)
				}}
			</p>
			<Button
				class="mt-1.5 self-start"
				variant="outline"
				:href="APP_PASSWORD_HELP"
				icon-right="lucide-arrow-up-right"
				:label="__('How to create one')"
			/>
		</div>
	</section>
</template>

<script setup lang="ts">
import { Button } from "frappe-ui";
import { translate as __ } from "../../utils/translate";
import { APP_PASSWORD_HELP } from "./google";
</script>
