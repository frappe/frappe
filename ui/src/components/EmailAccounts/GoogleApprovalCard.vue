<template>
	<section class="flex flex-col gap-4 rounded-6 border border-outline-gray-2 p-5">
		<div class="flex flex-col gap-1">
			<h4 class="text-base-semibold text-ink-gray-9">
				{{ __("Your Google admin approves Frappe once") }}
			</h4>
			<p class="text-p-sm text-ink-gray-6">
				{{
					__(
						"Google checks apps that read Gmail with your Workspace admin. Send them these steps, or follow them if you are the admin. It takes about two minutes."
					)
				}}
			</p>
		</div>
		<GmailAdminSteps :client-id="clientId" />
	</section>
</template>
<script setup lang="ts">
import { translate as __ } from "../../utils/translate";
import GmailAdminSteps from "./GmailAdminSteps.vue";

defineProps<{
	/** For a Google Workspace admin to allow; none when Frappe Cloud didn't send it. */
	clientId?: string | null;
}>();
</script>
