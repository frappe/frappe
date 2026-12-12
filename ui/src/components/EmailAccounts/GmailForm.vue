<template>
	<div class="flex flex-col gap-4">
		<form class="flex flex-col gap-4" novalidate @submit.prevent="guided ? next() : check()">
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
				v-if="!guide"
				v-model="email"
				type="email"
				:label="__('Email address')"
				placeholder="support@example.com"
				:description="__('The Gmail or Google Workspace email ID you\'re connecting.')"
				:error="invalid ? __('Enter a valid email address') : undefined"
				autofocus
				@blur="check"
			>
				<template #prefix>
					<img :src="GMAIL_LOGO" alt="" class="size-4 object-contain" />
				</template>
			</TextInput>
			<template v-if="guide">
				<AppPasswordCard v-if="kind === 'personal'" />
				<GmailAdminSteps v-else-if="!unavailable" :client-id="clientId" />
			</template>
			<Transition
				v-else-if="!guided"
				mode="out-in"
				enter-active-class="transition-opacity duration-150 ease-out motion-reduce:transition-none"
				enter-from-class="opacity-0"
				leave-active-class="transition-opacity duration-100 ease-in motion-reduce:transition-none"
				leave-to-class="opacity-0"
			>
				<div
					v-if="kind === 'personal'"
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
				<GmailAdminSteps
					v-else-if="kind === 'company' && !unavailable"
					:client-id="clientId"
				/>
			</Transition>
			<ErrorMessage v-if="error" :message="error" />
		</form>
		<div v-if="guided" class="flex flex-row-reverse items-center gap-3">
			<Button
				v-if="!guide"
				variant="solid"
				:label="__('Continue')"
				:disabled="!kindOf(email.trim())"
				@click="next"
			/>
			<template v-else-if="kind === 'personal'">
				<Button variant="solid" :label="__('Continue')" @click="submit" />
				<p :class="hint">{{ __("Next, you'll paste your app password.") }}</p>
			</template>
			<template v-else-if="adminFirst">
				<Button
					variant="solid"
					:label="__('Sign in with Google')"
					icon-right="lucide-arrow-up-right"
					:loading="connecting"
					@click="submit"
				/>
				<p :class="hint">{{ __("Approval may take a few minutes.") }}</p>
			</template>
			<Button
				v-else-if="unavailable"
				variant="solid"
				:label="__('Set up manually')"
				@click="emit('manual', email)"
			/>
			<template v-else>
				<Button
					variant="solid"
					:label="__('Continue')"
					icon-right="lucide-arrow-up-right"
					:loading="connecting"
					@click="submit"
				/>
				<Button
					:label="__('Set up manually')"
					:disabled="connecting"
					@click="emit('manual', email)"
				/>
			</template>
		</div>
		<div v-else class="mt-2 flex flex-col gap-2">
			<template v-if="kind === 'company' && !unavailable">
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
import { Button, ErrorMessage, TextInput } from "frappe-ui";
import { computed, ref, watch } from "vue";
import { translate as __ } from "../../utils/translate";
import AppPasswordCard from "./AppPasswordCard.vue";
import Banner from "./Banner.vue";
import GmailAdminSteps from "./GmailAdminSteps.vue";
import { APP_PASSWORD_HELP } from "./google";
import { mailboxAddress, serviceOf } from "./services";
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
const GMAIL_LOGO = serviceOf({ service: "GMail" }).logo;
/** Guided mode puts the hint at the start of the buttons' row. */
const hint = "me-auto text-p-base text-ink-gray-6";

const email = ref(props.initialEmail ?? "");
/** The address as of the last blur or submit, which the steps and actions follow. */
const checked = ref(email.value);
const wrongMailbox = ref(Boolean(props.wrongMailbox));
const unavailable = ref(false);
const connecting = ref(false);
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
/** Guided mode's second page: the app password guide or the admin's steps, after Continue. */
const guide = ref(Boolean(props.guided && kindOf(email.value)));
/** Onboarding with a Workspace address: explain Google's approval, sign in from the admin's steps. */
const adminFirst = computed(
	() => kind.value === "company" && !unavailable.value && props.guided && !props.blocked
);
const invalid = computed(
	() => Boolean(checked.value) && !kind.value && !kindOf(email.value.trim())
);

function check() {
	checked.value = email.value.trim();
}

function next() {
	check();
	if (!kind.value) return;
	if (kind.value === "company" && unavailable.value) return emit("manual", checked.value);
	guide.value = true;
}

/** Leaves the second page for the address; false when there is no page to go back to. */
function back() {
	if (!guide.value) return false;
	guide.value = false;
	error.value = null;
	return true;
}
defineExpose({ back });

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
