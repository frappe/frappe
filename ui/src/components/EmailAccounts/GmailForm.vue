<template>
	<div class="flex flex-col gap-4">
		<form class="flex flex-col gap-4" novalidate @submit.prevent="checked = email.trim()">
			<Banner
				v-if="unavailable"
				:title="__('Google sign-in isn\'t available right now')"
				:description="__('You can still connect with an app password.')"
			/>
			<Banner
				v-else-if="wrongMailbox"
				theme="red"
				:title="__('You signed in with another Google account')"
				:description="
					adminFirst
						? __('That isn\'t the address you entered. Sign in with {0}.', [email])
						: __(
								'That isn\'t the address you entered. Sign in with {0}, or set up manually.',
								[email]
						  )
				"
			/>
			<TextInput
				v-model="email"
				type="email"
				:label="__('Email address')"
				placeholder="support@example.com"
				:description="__('The Gmail or Google Workspace email ID you\'re connecting.')"
				:error="invalid ? __('Enter a valid email address') : undefined"
				autofocus
				@blur="checked = email.trim()"
			/>
			<AppPasswordCard v-if="kind === 'personal' && guided" />
			<div
				v-else-if="kind === 'personal'"
				class="flex flex-wrap items-center gap-3 rounded-6 bg-surface-gray-1 p-3"
			>
				<div class="flex min-w-0 flex-1 basis-64 flex-col gap-1">
					<span class="text-base-medium text-ink-gray-8">
						{{ __("Personal Gmail connects with an app password") }}
					</span>
					<p class="text-p-base text-ink-gray-6">
						{{
							__(
								"Turn on 2-Step Verification, then create a 16-character app password in your Google Account."
							)
						}}
					</p>
				</div>
				<Button
					variant="outline"
					:href="APP_PASSWORD_HELP"
					icon-right="lucide-arrow-up-right"
					:label="__('How to create one')"
				/>
			</div>
			<GoogleApprovalCard v-else-if="adminFirst" :client-id="clientId" />
			<section
				v-else-if="kind === 'company' && !unavailable"
				class="flex flex-col gap-3 rounded-5 border border-outline-gray-2 p-3"
			>
				<div class="flex flex-col gap-1">
					<h4 class="text-p-base-medium text-ink-gray-8">
						{{ __("Your Google Workspace admin must allow Frappe first") }}
					</h4>
					<p class="text-p-base text-ink-gray-6">
						{{
							__(
								"This is a one-time step. Send these steps to your admin, or follow them if you are the admin."
							)
						}}
					</p>
				</div>
				<GmailAdminSteps :client-id="clientId" />
			</section>
			<ErrorMessage v-if="error" :message="error" />
		</form>
		<div class="mt-2 flex flex-col gap-2">
			<template v-if="adminFirst">
				<Button
					variant="solid"
					size="md"
					icon-left="lucide-shield-check"
					:label="__('Continue as admin')"
					@click="adminStepsOpen = true"
				/>
				<Dialog
					v-model:open="adminStepsOpen"
					:title="__('Approve Frappe in Google Admin')"
				>
					<GmailAdminSteps :client-id="clientId">
						<div class="flex flex-col gap-1.5 border-t border-outline-gray-1 pt-4">
							<Button
								variant="solid"
								size="md"
								:label="__('Sign in with Google')"
								icon-right="lucide-arrow-up-right"
								:loading="connecting"
								@click="submit"
							/>
							<p class="text-center text-p-sm text-ink-gray-5">
								{{ __("Approval can take a few minutes to apply.") }}
							</p>
						</div>
					</GmailAdminSteps>
				</Dialog>
			</template>
			<template v-else-if="kind === 'company' && !unavailable">
				<Button
					variant="solid"
					size="md"
					:label="__('Continue')"
					icon-right="lucide-arrow-up-right"
					:loading="connecting"
					@click="submit"
				/>
				<Button
					size="md"
					:label="__('Set up manually')"
					:disabled="connecting"
					@click="emit('manual', email)"
				/>
			</template>
			<template v-else-if="kind === 'company'">
				<Button
					variant="solid"
					size="md"
					:label="__('Set up manually')"
					@click="emit('manual', email)"
				/>
			</template>
			<template v-else>
				<Button
					variant="solid"
					size="md"
					:label="__('Continue')"
					:disabled="!kindOf(email.trim())"
					@click="submit"
				/>
				<p v-if="kind" class="text-center text-p-sm text-ink-gray-6">
					{{ __("Opens the setup form with this address filled in.") }}
				</p>
			</template>
		</div>
	</div>
</template>

<script setup lang="ts">
import { Button, Dialog, ErrorMessage, TextInput } from "frappe-ui";
import { computed, ref, watch } from "vue";
import { translate as __ } from "../../utils/translate";
import AppPasswordCard from "./AppPasswordCard.vue";
import Banner from "./Banner.vue";
import GmailAdminSteps from "./GmailAdminSteps.vue";
import GoogleApprovalCard from "./GoogleApprovalCard.vue";
import { APP_PASSWORD_HELP } from "./google";
import { mailboxAddress } from "./services";
import type { EmailAccountsController } from "./types";

const props = defineProps<{
	controller: EmailAccountsController;
	/** For a Google Workspace admin to allow; none when Frappe Cloud didn't send it. */
	clientId?: string | null;
	/** The address to start with. */
	initialEmail?: string;
	/** Whether the last sign-in for `initialEmail` came back with another account. */
	wrongMailbox?: boolean;
	/** Onboarding layout: sign in first, the admin's steps one click away. */
	guided?: boolean;
	/** Whether Google blocked the last sign-in until an admin allows Frappe. */
	blocked?: boolean;
}>();
const emit = defineEmits<{ manual: [email: string] }>();

const email = ref(props.initialEmail ?? "");
/** The address as of the last blur or submit, which the steps and actions follow. */
const checked = ref(email.value);
const wrongMailbox = ref(Boolean(props.wrongMailbox));
const unavailable = ref(false);
const connecting = ref(false);
const adminStepsOpen = ref(false);
const error = ref<unknown>(null);
watch(email, (value) => {
	if (value !== props.initialEmail) wrongMailbox.value = false;
});

function kindOf(value: string) {
	const address = mailboxAddress(value);
	if (!address) return null;
	return /@(gmail|googlemail)\.com$/i.test(address) ? "personal" : "company";
}
const kind = computed(() => kindOf(checked.value));
/** Onboarding with a Workspace address: explain Google's approval, sign in from the admin's steps. */
const adminFirst = computed(
	() => kind.value === "company" && !unavailable.value && props.guided && !props.blocked
);
const invalid = computed(
	() => Boolean(checked.value) && !kind.value && !kindOf(email.value.trim())
);

async function submit() {
	const address = email.value.trim();
	checked.value = address;
	if (!kind.value) return;
	if (kind.value === "personal" || unavailable.value) return emit("manual", address);
	error.value = null;
	connecting.value = true;
	try {
		if (await props.controller.connect("GMail", address)) return;
		unavailable.value = true;
	} catch (e) {
		error.value = e;
	}
	connecting.value = false;
}
</script>
