<template>
	<section class="overflow-hidden rounded-6 border border-outline-gray-2">
		<AppPasswordDemo class="border-b border-outline-gray-1" />
		<div class="flex flex-col gap-1.5 px-5 py-4">
			<p class="text-p-sm text-ink-gray-6">
				<template v-for="(part, i) in steps" :key="i">
					<strong v-if="i % 2" class="font-medium text-ink-gray-8">{{ part }}</strong>
					<template v-else>{{ part }}</template>
				</template>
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
import AppPasswordDemo from "./AppPasswordDemo.vue";
import { APP_PASSWORD_HELP } from "./google";

const bold = [__("2-Step Verification"), __("app password")];
/** The sentence split at its placeholders: odd parts are the bold terms. */
const steps = __(
	"Turn on {0}, create an {1} in your Google Account, then paste it on the next screen.",
	["{0}", "{1}"]
)
	.split(/\{(\d)\}/)
	.map((part, i) => (i % 2 ? bold[Number(part)] : part));
</script>
