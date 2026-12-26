<template>
	<div v-if="guided" class="flex flex-col gap-4">
		<SignInResult
			v-if="oauthResult"
			v-model:result="oauthResult"
			:mailbox="mailbox"
			:provider="provider"
			:controller="controller"
			@gmail="(email) => openGmail({ email, blocked: true })"
		/>
		<div
			v-if="added"
			class="flex items-center gap-3 rounded-5 border border-outline-gray-2 p-3"
		>
			<img
				v-if="serviceOf(added).logo"
				:src="serviceOf(added).logo"
				alt=""
				class="size-6 shrink-0 object-contain"
			/>
			<span v-else class="lucide-mail size-6 shrink-0 text-ink-gray-6" aria-hidden="true" />
			<p class="min-w-0 flex-1 truncate text-base text-ink-gray-8">{{ added.email_id }}</p>
			<Badge :label="__('Connected')" theme="green" variant="subtle" />
		</div>
		<div v-else-if="landing && controller.loading" class="flex justify-center py-6">
			<Spinner size="lg" class="text-ink-gray-5" />
		</div>
		<AccountAdd
			v-else
			ref="add"
			guided
			:controller="controller"
			:providers="providers"
			:gmail="gmail"
			@created="onCreated"
			@dirty="(value) => (dirty = value)"
		/>
	</div>
	<AccountAdd
		v-else-if="view === 'add'"
		:controller="controller"
		:providers="providers"
		:gmail="gmail"
		@back="backToList('')"
		@created="onCreated"
		@dirty="(value) => (dirty = value)"
	/>
	<AccountEdit
		v-else-if="editing"
		:controller="controller"
		:account="editing"
		@back="backToList"
		@dirty="(value) => (dirty = value)"
	/>
	<AccountList
		v-else
		v-model:oauth-result="oauthResult"
		:oauth-mailbox="mailbox"
		:oauth-provider="provider"
		:controller="controller"
		:focus="returnFocus"
		@add="view = 'add'"
		@gmail="(email) => openGmail({ email, blocked: true })"
		@open="(name) => (editing = controller.accounts.find((a) => a.name === name))"
	/>
</template>

<script setup lang="ts">
import { Badge, Spinner, toast } from "frappe-ui";
import { computed, h, onBeforeUnmount, onMounted, ref, shallowRef, watch } from "vue";
import { translate as __ } from "../../utils/translate";
import AccountAdd from "./AccountAdd.vue";
import AccountEdit from "./AccountEdit.vue";
import AccountList from "./AccountList.vue";
import { errorText, isConnectedResult, serviceOf } from "./services";
import SignInResult from "./SignInResult.vue";
import type { EmailAccount, EmailAccountDoc } from "./types";
import { useEmailAccounts } from "./useEmailAccounts";

const props = defineProps<{
	/** The DocType incoming mail is appended to, e.g. `"HD Ticket"`. */
	doctype: string;
	/** Email Account `service` values to offer tiles for, `""` being Custom email; all by default. */
	providers?: string[];
	/** Onboarding: only adds a mailbox, then shows it as connected; no list or edit. */
	guided?: boolean;
	/** The host's own Email Account Check fields, shown as switches on the add and edit forms. */
	extraFields?: string[];
}>();
const emit = defineEmits<{
	/** A mailbox was added, with a password or API key or by one-click sign-in. */
	created: [service: string, account?: EmailAccount];
}>();
/**
 * Whether an add or edit form has unsaved changes; the host reads it to guard its own
 * navigation.
 */
const dirty = defineModel<boolean>("dirty", { default: false });

const controller = useEmailAccounts(props.doctype, props.extraFields);

const oauthResult = ref(controller.signIn?.result ?? null);
const mailbox = controller.signIn?.mailbox ?? null;
const provider = controller.signIn?.provider ?? null;

const view = ref<"list" | "add">(props.guided ? "add" : "list");
const added = shallowRef<EmailAccount>();
const add = ref<InstanceType<typeof AccountAdd>>();
/** Guided mode's screen, for the host's Back and step actions. */
const screen = computed(() => (added.value ? "connected" : add.value?.screen ?? "providers"));
defineExpose({ screen, back: () => add.value?.back() });

const landing = isConnectedResult(oauthResult.value);
const gmail = shallowRef<{ email: string; wrongMailbox?: boolean; blocked?: boolean }>();
function openGmail(start: { email: string; wrongMailbox?: boolean; blocked?: boolean }) {
	oauthResult.value = null;
	gmail.value = start;
	view.value = "add";
}
if (
	oauthResult.value === "wrong_mailbox" &&
	provider === "google" &&
	mailbox &&
	controller.signIn?.started
)
	openGmail({ email: mailbox, wrongMailbox: true });
const editing = shallowRef<EmailAccount>();
watch(
	() => controller.accounts,
	(accounts) => {
		const name = editing.value?.name;
		editing.value = accounts.find((a) => a.name === name) ?? editing.value;
	}
);

const returnFocus = ref<string>();
function backToList(focus: string) {
	returnFocus.value = focus;
	dirty.value = false;
	gmail.value = undefined;
	view.value = "list";
	editing.value = undefined;
}

function onCreated(service: string, saved: EmailAccountDoc) {
	const account = controller.accounts.find((a) => a.name === saved.name);
	if (props.guided) added.value = account;
	else backToList("");
	emit("created", service, account);
}

const connected = oauthResult.value === "connected";
if (connected || oauthResult.value === "reconnected") {
	const message = connected
		? mailbox
			? __("Connected {0}", [mailbox])
			: __("Mailbox connected")
		: mailbox
		? __("Reconnected {0}", [mailbox])
		: __("Mailbox reconnected");
	toast.success(() => h("span", message));
	oauthResult.value = null;
}

watch(
	() => controller.signIn?.account,
	(account) => {
		if (!account) return;
		if (props.guided) added.value = account;
		emit("created", account.service, account);
	}
);
watch(
	() => controller.signIn?.error,
	(e) => e && toast.error(errorText(e) || __("Couldn't change the default account"))
);

onMounted(() => controller.load());
onBeforeUnmount(() => (dirty.value = false));
</script>
