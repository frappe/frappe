<template>
	<div class="flex h-full flex-col">
		<BackHeader
			v-if="!guided"
			ref="header"
			:title="title"
			:dirty="dirty"
			:disabled="saving || Boolean(connecting)"
			@back="back"
		>
			<template v-if="selected" #actions>
				<Button
					type="submit"
					:form="formId"
					variant="solid"
					:label="__('Create')"
					:loading="saving"
				/>
			</template>
		</BackHeader>
		<ScrollArea class="-mx-3 min-h-0 flex-1" viewport-class="px-3">
			<template v-if="selected">
				<form
					:id="formId"
					class="flex flex-col gap-4"
					:class="{ 'mt-6': !guided }"
					novalidate
					@submit.prevent="create"
				>
					<Banner
						v-if="unavailable"
						:title="__('{0} sign-in isn\'t available right now', [selected.label])"
						:description="__('You can still set it up manually.')"
					/>
					<p v-if="selected.help && !guided" class="text-p-sm text-ink-gray-6">
						{{ selected.help }}
						<a
							:href="selected.helpLink"
							target="_blank"
							rel="noopener"
							class="text-ink-gray-8 underline"
						>
							{{ __("Learn more") }}
							<span
								class="lucide-arrow-up-right inline-block size-3"
								aria-hidden="true"
							/>
							<span class="sr-only">{{ __("(opens in new tab)") }}</span>
						</a>
					</p>
					<fieldset :disabled="saving">
						<AccountFields
							v-model:form="form"
							:service="selected"
							:guided="guided"
							:fixed-email="guided && emailFromGmail"
							:extra-fields="controller.extraFields"
							:error="invalid"
						/>
					</fieldset>
					<Button
						v-if="guided"
						class="mt-5 self-end"
						type="submit"
						variant="solid"
						:label="__('Sign in')"
						:loading="saving"
					/>
				</form>
			</template>
			<GmailForm
				v-else-if="guided && gmailOpen"
				ref="gmailForm"
				:key="gmailVisits"
				:controller="controller"
				:client-id="oneClick.data?.GMail?.client_id"
				:initial-email="gmailStart?.email"
				:wrong-mailbox="gmailStart?.wrongMailbox"
				:blocked="gmailStart?.blocked"
				guided
				@manual="setUpGmail"
			/>
			<template v-else>
				<h3
					:id="headingId"
					class="text-base-semibold text-ink-gray-8"
					:class="guided ? 'sr-only' : 'mb-3 mt-6'"
				>
					{{ __("Choose your email provider") }}
				</h3>
				<div
					ref="tiles"
					role="group"
					:aria-labelledby="headingId"
					class="grid grid-cols-1 gap-2"
					:class="guided ? 'sm:grid-cols-2' : 'sm:grid-cols-3'"
				>
					<Button
						v-for="s in offered"
						:key="s.service"
						variant="outline"
						class="[justify-content:start] hover:border-outline-gray-4"
						:class="guided ? '[height:auto] py-2.5' : '[height:theme(spacing.11)]'"
						:label="s.label"
						:loading="connecting === s"
						:disabled="Boolean(connecting) && connecting !== s"
						@click="choose(s)"
					>
						<template #prefix>
							<img
								v-if="s.logo"
								:src="s.logo"
								alt=""
								class="size-6 object-contain"
							/>
							<span
								v-else
								class="lucide-mail size-6 text-ink-gray-6"
								aria-hidden="true"
							/>
						</template>
						<span v-if="guided" class="flex min-w-0 flex-col text-left">
							<span class="truncate text-base text-ink-gray-8">{{ s.label }}</span>
							<span class="truncate text-sm text-ink-gray-5">{{ hint(s) }}</span>
						</span>
						<template v-else>{{ s.label }}</template>
					</Button>
				</div>
				<ErrorMessage v-if="connectError" class="mt-3" :message="connectError" />
			</template>
		</ScrollArea>
		<GmailConnect
			v-if="!guided"
			v-model:open="gmailOpen"
			:controller="controller"
			:client-id="oneClick.data?.GMail?.client_id"
			:initial-email="gmailStart?.email"
			:wrong-mailbox="gmailStart?.wrongMailbox"
			@manual="setUpGmail"
		/>
	</div>
</template>

<script setup lang="ts">
import { Button, ErrorMessage, ScrollArea, toast } from "frappe-ui";
import { computed, nextTick, ref, shallowRef, useId, watch } from "vue";
import { translate as __ } from "../../utils/translate";
import AccountFields from "./AccountFields.vue";
import BackHeader from "../Settings/BackHeader.vue";
import Banner from "./Banner.vue";
import GmailConnect from "./GmailConnect.vue";
import GmailForm from "./GmailForm.vue";
import { emptyForm, errorText, services, validate, wrongPasswordError } from "./services";
import type { EmailAccountDoc, EmailAccountsController, EmailService, FieldError } from "./types";
import { useOneClick } from "./useEmailAccounts";

const props = defineProps<{
	controller: EmailAccountsController;
	providers?: string[];
	/** Opens on Gmail's Connect dialog with this address. */
	gmail?: { email: string; wrongMailbox?: boolean; blocked?: boolean };
	/** Onboarding layout: no header on the tiles, Gmail's steps in place of its dialog. */
	guided?: boolean;
}>();
const emit = defineEmits<{
	back: [];
	created: [service: string, account: EmailAccountDoc];
	dirty: [dirty: boolean];
}>();

const oneClick = useOneClick();
const offered = computed(() =>
	props.providers ? services.filter((s) => props.providers!.includes(s.service)) : services
);
const selected = shallowRef<EmailService | null>(null);
const connecting = shallowRef<EmailService | null>(null);
const connectError = ref<unknown>(null);
const unavailable = ref(false);
const headingId = useId();
const formId = useId();
const blank = JSON.stringify(emptyForm(undefined, props.controller.extraFields));
const form = ref(emptyForm(undefined, props.controller.extraFields));
const dirty = computed(() => JSON.stringify(form.value) !== blank);
watch(dirty, (value) => emit("dirty", value));
const invalid = ref<FieldError>();
watch(form, () => (invalid.value = undefined), { deep: true });
/** Whether the address came from the Gmail screen, so the form keeps it as is. */
const emailFromGmail = ref(false);
const saving = ref(false);
const gmailStart = shallowRef(props.gmail);
const gmailOpen = ref(Boolean(props.gmail));
/** Remounts the Gmail screen when the host opens it again, so it starts from the new address. */
const gmailVisits = ref(0);
watch(
	() => props.gmail,
	(start) => {
		if (!start) return;
		selected.value = null;
		gmailStart.value = start;
		gmailOpen.value = true;
		gmailVisits.value++;
	}
);

function hint(service: EmailService) {
	if (oneClick.data?.[service.service]) return __("Sign in with one click");
	if (service.outgoingOnly) return __("Sending only");
	if (service.kind === "frappe-mail") return __("API key");
	if (service.kind === "custom") return __("IMAP and SMTP");
	return __("App password");
}

async function choose(service: EmailService) {
	connectError.value = null;
	if (oneClick.loading) await oneClick.promise?.catch(() => {});
	if (service.service === "GMail" && oneClick.data?.GMail) {
		gmailStart.value = undefined;
		gmailOpen.value = true;
		return;
	}
	if (oneClick.data?.[service.service]) {
		connecting.value = service;
		try {
			if (await props.controller.connect(service.service)) return;
		} catch (e) {
			connectError.value = e;
			connecting.value = null;
			await nextTick();
			if (document.activeElement === document.body)
				tiles.value?.querySelectorAll("button")[offered.value.indexOf(service)]?.focus();
			return;
		}
		connecting.value = null;
		unavailable.value = true;
	}
	selected.value = service;
	emailFromGmail.value = false;
	await nextTick();
	header.value?.focus();
}

async function setUpGmail(email: string) {
	gmailOpen.value = false;
	selected.value = services.find((s) => s.service === "GMail")!;
	form.value.email_id = email;
	emailFromGmail.value = true;
	await nextTick();
	header.value?.focus();
}

const header = ref<{ focus(): void }>();
const title = computed(() => {
	const service = selected.value;
	if (!service) return __("New email account");
	if (service.kind === "custom") return __("New custom email account");
	return __("New {0} account", [service.label]);
});

const tiles = ref<HTMLElement>();
const gmailForm = ref<InstanceType<typeof GmailForm>>();
async function back() {
	if (props.guided && gmailOpen.value && !selected.value) {
		if (gmailForm.value?.back()) return;
		gmailOpen.value = false;
		gmailStart.value = undefined;
		await nextTick();
		const i = offered.value.findIndex((s) => s.service === "GMail");
		tiles.value?.querySelectorAll("button")[i]?.focus();
		return;
	}
	if (!selected.value) return emit("back");
	if (props.guided && emailFromGmail.value) {
		gmailStart.value = { email: form.value.email_id };
		gmailOpen.value = true;
	}
	const i = offered.value.indexOf(selected.value);
	selected.value = null;
	unavailable.value = false;
	form.value = emptyForm(undefined, props.controller.extraFields);
	emailFromGmail.value = false;
	await nextTick();
	tiles.value?.querySelectorAll("button")[i]?.focus();
}

/** Guided mode has no Back of its own: the host shows one while `screen` isn't `providers`. */
const screen = computed(() =>
	selected.value ? "form" : props.guided && gmailOpen.value ? "gmail" : "providers"
);
defineExpose({ screen, back });

async function create() {
	const service = selected.value!;
	invalid.value = validate(service, form.value);
	if (invalid.value) return;
	const focused = document.activeElement as HTMLElement | null;
	saving.value = true;
	try {
		const account = await props.controller.create(service, form.value);
		toast.success(__("Email account created"));
		emit("created", service.service, account);
	} catch (e) {
		invalid.value = wrongPasswordError(e, service);
		if (!invalid.value) toast.error(errorText(e) || __("Couldn't create the email account"));
		saving.value = false;
		await nextTick();
		if (document.activeElement === document.body) focused?.focus();
	} finally {
		saving.value = false;
	}
}
</script>
