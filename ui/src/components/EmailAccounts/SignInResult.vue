<template>
	<Banner
		:theme="receiveOnly ? 'amber' : result === 'cancelled' ? 'gray' : 'red'"
		:title="
			receiveOnly
				? mailbox
					? __('Connected {0} for receiving only', [mailbox])
					: __('Connected for receiving only')
				: mailbox
				? __('Couldn\'t connect {0}', [mailbox])
				: __('Couldn\'t connect the mailbox')
		"
		dismissible
		@dismiss="dismiss"
	>
		<template #description>
			<template v-if="result === 'connected_smtp_disabled'">
				{{
					defaultOutgoing
						? __(
								"SMTP AUTH is turned off for this mailbox. Replies go out from {0}.",
								[defaultOutgoing]
						  )
						: __(
								"SMTP AUTH is turned off for this mailbox, so replies can't go out from it yet."
						  )
				}}
			</template>
			<template v-else-if="receiveOnly">
				{{
					defaultOutgoing
						? __(
								"Microsoft doesn't let this mailbox send email from other apps. Replies go out from {0}.",
								[defaultOutgoing]
						  )
						: __(
								"Microsoft doesn't let this mailbox send email from other apps, so replies can't go out from it."
						  )
				}}
			</template>
			<template v-else>{{ oauthMessage(result, provider) }}</template>
			<a
				v-if="helpLink"
				:href="helpLink"
				target="_blank"
				rel="noopener"
				class="text-ink-gray-8 underline"
			>
				{{ __("How to turn it on") }}
				<span class="lucide-arrow-up-right inline-block size-3" aria-hidden="true" />
				<span class="sr-only">{{ __("(opens in new tab)") }}</span>
			</a>
			<button
				v-if="adminSteps"
				type="button"
				class="text-ink-gray-8 underline"
				@click="emit('gmail', mailbox ?? '')"
			>
				{{ __("Show what your admin needs") }}
			</button>
		</template>
	</Banner>
</template>

<script setup lang="ts">
import { computed } from "vue";
import { translate as __ } from "../../utils/translate";
import Banner from "./Banner.vue";
import { isReceiveOnlyResult, oauthHelpLink, oauthMessage } from "./services";
import type { EmailAccountsController } from "./types";
import { useOneClick } from "./useEmailAccounts";

const props = defineProps<{
	controller: EmailAccountsController;
	/** The mailbox the sign-in result is about, when it is known. */
	mailbox?: string | null;
	/** The provider the sign-in went to, when it is known. */
	provider?: string | null;
}>();
const emit = defineEmits<{ dismiss: []; gmail: [email: string] }>();
/**
 * A sign-in result: `connected_receive_only`, `connected_smtp_disabled` or the code of why it
 * failed; null once dismissed.
 */
const result = defineModel<string | null>("result", { required: true });
const oneClick = useOneClick();
const helpLink = computed(() => oauthHelpLink(result.value!, props.provider));
const receiveOnly = computed(() => isReceiveOnlyResult(result.value));
const defaultOutgoing = computed(
	() => props.controller.accounts.find((a) => a.default_outgoing)?.email_id
);
const adminSteps = computed(
	() =>
		result.value === "admin_approval" &&
		props.provider === "google" &&
		Boolean(oneClick.data?.GMail)
);

function dismiss() {
	result.value = null;
	emit("dismiss");
}
</script>
