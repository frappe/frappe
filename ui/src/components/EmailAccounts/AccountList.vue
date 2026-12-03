<template>
	<div class="flex h-full flex-col">
		<div class="flex shrink-0 items-start justify-between gap-4">
			<div class="flex min-w-0 flex-col gap-1">
				<h2 :id="ids.heading" class="text-lg-semibold text-ink-gray-8">
					{{ __("Email Accounts") }}
				</h2>
				<p class="text-p-sm text-ink-gray-6">
					{{ __("Connect mailboxes to send and receive email.") }}
				</p>
			</div>
			<Button
				v-if="!controller.error"
				ref="newButton"
				class="shrink-0"
				variant="solid"
				icon-left="lucide-plus"
				:label="__('New')"
				@click="emit('add')"
			/>
		</div>
		<Banner
			v-if="oauthResult"
			class="mt-6 shrink-0"
			:theme="receiveOnly ? 'amber' : oauthResult === 'cancelled' ? 'gray' : 'red'"
			:title="
				receiveOnly
					? oauthMailbox
						? __('Connected {0} for receiving only', [oauthMailbox])
						: __('Connected for receiving only')
					: oauthMailbox
					? __('Couldn\'t connect {0}', [oauthMailbox])
					: __('Couldn\'t connect the mailbox')
			"
			dismissible
			@dismiss="dismissResult"
		>
			<template #description>
				<template v-if="receiveOnly">
					{{
						defaultOutgoing
							? __(
									"Microsoft doesn't let this mailbox send email from other apps. Replies go out from {0}.",
									[defaultOutgoing]
							  )
							: __(
									"Microsoft doesn't let this mailbox send email from other apps. Replies go out from your default outgoing account."
							  )
					}}
				</template>
				<template v-else>{{ oauthMessage(oauthResult, oauthProvider) }}</template>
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
					@click="emit('gmail', oauthMailbox ?? '')"
				>
					{{ __("Show what your admin needs") }}
				</button>
			</template>
		</Banner>
		<div
			v-if="controller.loading && !controller.accounts.length && !controller.error"
			class="flex flex-1 items-center justify-center"
		>
			<Spinner size="lg" class="text-ink-gray-5" />
		</div>
		<div
			v-else-if="!controller.error && !controller.accounts.length"
			class="flex flex-1 flex-col items-center justify-center gap-2 text-center"
		>
			<span class="lucide-mail size-6 text-ink-gray-5" aria-hidden="true" />
			<p class="text-base-medium text-ink-gray-8">{{ __("No email accounts yet") }}</p>
			<p class="text-p-sm text-ink-gray-6">
				{{ __("Add one to start sending and receiving email.") }}
			</p>
			<Button class="mt-2" :label="__('New email account')" @click="emit('add')" />
		</div>
		<Banner
			v-else-if="controller.error"
			ref="loadError"
			class="mt-6 shrink-0"
			theme="red"
			:title="__('Couldn\'t load email accounts')"
			:description="errorText(controller.error)"
		>
			<template #actions>
				<Button
					variant="outline"
					:label="__('Retry')"
					:loading="controller.loading"
					@click="retry"
				/>
			</template>
		</Banner>
		<template v-else>
			<div class="mt-6 grid shrink-0 grid-cols-[repeat(auto-fill,minmax(16rem,1fr))] gap-4">
				<div class="flex min-w-0 flex-col gap-1.5">
					<label :for="ids.incoming" class="text-sm text-ink-gray-7">
						{{ __("Default incoming") }}
					</label>
					<Select
						:id="ids.incoming"
						:model-value="defaultOf('incoming')"
						:options="defaultOptions('enable_incoming')"
						align="end"
						@update:model-value="(v) => setDefault('incoming', v)"
					/>
				</div>
				<div class="flex min-w-0 flex-col gap-1.5">
					<label :for="ids.outgoing" class="text-sm text-ink-gray-7">
						{{ __("Default outgoing") }}
					</label>
					<Select
						:id="ids.outgoing"
						:model-value="defaultOf('outgoing')"
						:options="defaultOptions('enable_outgoing')"
						align="end"
						@update:model-value="(v) => setDefault('outgoing', v)"
					/>
				</div>
			</div>

			<div
				class="mt-6 flex shrink-0 items-center border-b border-outline-gray-2 ps-2 pb-2 text-sm text-ink-gray-5"
				aria-hidden="true"
			>
				<span class="min-w-0 flex-1 truncate">{{ __("Mailbox") }}</span>
				<span class="w-16 shrink-0 text-center">{{ __("Receive") }}</span>
				<span class="w-16 shrink-0 text-center">{{ __("Send") }}</span>
				<span class="w-8 shrink-0" />
			</div>
			<!-- only the mailboxes scroll; the defaults stay in view -->
			<ScrollArea class="-mx-3 min-h-0 flex-1" viewport-class="px-3">
				<ul ref="rows" :aria-labelledby="ids.heading" class="pb-4">
					<li
						v-for="(account, i) in controller.accounts.slice(0, shown)"
						:key="account.name"
						class="border-b border-outline-gray-1 py-1 transition-opacity last:border-b-0"
						:class="{ 'opacity-60': saving.has(account.name) }"
						:aria-busy="saving.has(account.name)"
					>
						<!-- inside the li, so the rounded hover leaves the row border straight -->
						<div
							class="flex min-w-0 items-center rounded-6"
							:class="{ 'hover:bg-surface-gray-1': !saving.has(account.name) }"
						>
							<!-- frappe-ui has no clickable row; ItemListRow is for listboxes -->
							<button
								type="button"
								data-open
								class="flex min-w-36 flex-1 items-center gap-3 rounded-6 px-2 py-1.5 text-start"
								:disabled="saving.has(account.name)"
								@click="emit('open', account.name)"
							>
								<Avatar size="lg" :class="{ 'opacity-60': isOff(account) }">
									<img
										v-if="serviceOf(account).logo"
										:src="serviceOf(account).logo"
										alt=""
										class="size-full object-contain"
									/>
									<span
										v-else
										class="lucide-mail block size-full text-ink-gray-6"
										aria-hidden="true"
									/>
								</Avatar>
								<span class="flex min-w-0 flex-1 flex-col gap-0.5">
									<span class="flex min-w-0 items-center gap-2">
										<span
											:id="`${ids.heading}-${i}`"
											class="truncate text-base-medium"
											:class="
												isOff(account)
													? 'text-ink-gray-5'
													: 'text-ink-gray-8'
											"
											:title="account.email_account_name"
										>
											{{ account.email_account_name }}
										</span>
										<!-- outside the truncated name, so a narrow row still says Disabled -->
										<Badge
											v-if="isOff(account)"
											class="shrink-0"
											size="sm"
											:label="__('Disabled')"
										/>
									</span>
									<span
										class="truncate text-sm"
										:class="
											isOff(account) ? 'text-ink-gray-4' : 'text-ink-gray-5'
										"
										:title="account.email_id"
									>
										{{ account.email_id }}
									</span>
								</span>
							</button>
							<div
								v-if="account.status === 'needs-reconnect'"
								role="group"
								:aria-labelledby="`${ids.heading}-${i}`"
								class="flex min-w-0 flex-wrap items-center justify-end gap-x-2 gap-y-1 ps-2"
							>
								<span
									class="flex min-w-0 items-center gap-1.5 text-sm text-ink-amber-8"
								>
									<span
										class="lucide-triangle-alert size-4 shrink-0"
										aria-hidden="true"
									/>
									<span class="truncate">{{ __("Mail has stopped") }}</span>
								</span>
								<Button
									v-if="reconnectable(account, oneClick.data)"
									class="shrink-0"
									variant="outline"
									:label="__('Reconnect')"
									:loading="reconnecting === account.name"
									:disabled="Boolean(reconnecting)"
									@click="reconnect(account, $event)"
								/>
								<Button
									v-else
									class="shrink-0"
									variant="outline"
									icon-right="lucide-arrow-up-right"
									:href="deskUrl(account.name)"
								>
									{{ __("Open in Desk") }}
									<span class="sr-only">{{ __("(opens in new tab)") }}</span>
								</Button>
							</div>
							<div
								v-else
								role="group"
								:aria-labelledby="`${ids.heading}-${i}`"
								class="flex shrink-0"
							>
								<span class="flex w-16 justify-center">
									<Switch
										size="md"
										:aria-label="__('Receive')"
										:model-value="
											saving.get(account.name)?.enable_incoming ??
											Boolean(account.enable_incoming)
										"
										:disabled="
											serviceOf(account).outgoingOnly ||
											saving.has(account.name)
										"
										@update:model-value="
											(on) => toggle(account, 'enable_incoming', on)
										"
									/>
								</span>
								<span class="flex w-16 justify-center">
									<Switch
										size="md"
										:aria-label="__('Send')"
										:model-value="
											saving.get(account.name)?.enable_outgoing ??
											Boolean(account.enable_outgoing)
										"
										:disabled="saving.has(account.name)"
										@update:model-value="
											(on) => toggle(account, 'enable_outgoing', on)
										"
									/>
								</span>
							</div>
							<span class="flex w-8 shrink-0 justify-end">
								<Spinner
									v-if="saving.has(account.name)"
									class="size-4 text-ink-gray-6"
								/>
								<Dropdown
									v-else
									align="end"
									:options="[
										{
											label: __('Edit'),
											icon: 'lucide-pencil',
											onClick: () => emit('open', account.name),
										},
									]"
								>
									<Button
										variant="ghost"
										icon="lucide-ellipsis"
										:aria-label="
											__('Actions for {0}', [account.email_account_name])
										"
									/>
								</Dropdown>
							</span>
						</div>
					</li>
				</ul>
				<Button
					v-if="controller.accounts.length > shown"
					class="mb-4 w-full"
					:label="__('Show more')"
					@click="showMore"
				/>
			</ScrollArea>
		</template>
	</div>
</template>

<script lang="ts">
import type { FunctionalComponent } from "vue";

const logoIcons = new Map<string, FunctionalComponent>();
</script>

<script setup lang="ts">
import {
	Avatar,
	Badge,
	Button,
	Dropdown,
	ScrollArea,
	Select,
	Spinner,
	Switch,
	toast,
} from "frappe-ui";
import { computed, h, nextTick, onMounted, reactive, ref, useId } from "vue";
import { translate as __ } from "../../utils/translate";
import Banner from "./Banner.vue";
import { confirmDefaultsOff } from "./confirmDiscard";
import {
	deskUrl,
	errorText,
	oauthHelpLink,
	oauthMessage,
	reconnectable,
	saveErrorText,
	serviceOf,
} from "./services";
import type { EmailAccount, EmailAccountsController } from "./types";
import { useOneClick } from "./useEmailAccounts";

const props = defineProps<{
	controller: EmailAccountsController;
	/** On mount, focus this account's row, or for "" the New button, or Retry if loading failed. */
	focus?: string;
	/** The mailbox the sign-in result is about, when it is known. */
	oauthMailbox?: string | null;
	/** The provider the sign-in went to, when it is known. */
	oauthProvider?: string | null;
}>();
const emit = defineEmits<{ add: []; open: [name: string]; gmail: [email: string] }>();
const oneClick = useOneClick();
const oauthResult = defineModel<string | null>("oauthResult");
const helpLink = computed(
	() => oauthResult.value && oauthHelpLink(oauthResult.value, props.oauthProvider)
);
const receiveOnly = computed(() => oauthResult.value === "connected_receive_only");
const defaultOutgoing = computed(
	() => props.controller.accounts.find((a) => a.default_outgoing)?.email_id
);
const adminSteps = computed(
	() =>
		oauthResult.value === "admin_approval" &&
		props.oauthProvider === "google" &&
		Boolean(oneClick.data?.GMail)
);
const ids = { heading: useId(), incoming: useId(), outgoing: useId() };

const newButton = ref<{ $el: HTMLElement }>();
const loadError = ref<{ $el: HTMLElement }>();
const rows = ref<HTMLElement>();
const PAGE = 10;
const focusIndex = props.controller.accounts.findIndex((a) => a.name === props.focus);
// rows render a page at a time; the one to focus is always among them
const shown = ref(Math.ceil((focusIndex + 1) / PAGE) * PAGE || PAGE);
onMounted(() => {
	if (props.focus === undefined) return;
	(
		rows.value?.querySelectorAll<HTMLElement>("[data-open]")[focusIndex] ?? newOrRetry()
	)?.focus();
});

async function showMore() {
	const first = shown.value;
	shown.value += PAGE;
	await nextTick();
	rows.value?.querySelectorAll<HTMLElement>("[data-open]")[first]?.focus();
}

function newOrRetry() {
	return newButton.value?.$el ?? loadError.value?.$el.querySelector("button");
}

async function retry() {
	await props.controller.load();
	await nextTick();
	if (document.activeElement === document.body) newOrRetry()?.focus();
}

function dismissResult() {
	oauthResult.value = null;
	newOrRetry()?.focus();
}

function isOff(account: EmailAccount) {
	return !account.enable_incoming && !account.enable_outgoing;
}

function defaultOf(kind: "incoming" | "outgoing") {
	return (
		pending[kind] ?? props.controller.accounts.find((a) => a[`default_${kind}`])?.name ?? ""
	);
}

function defaultOptions(enabled: "enable_incoming" | "enable_outgoing") {
	return [
		{ label: __("None"), value: "" },
		...props.controller.accounts
			.filter((a) => a[enabled])
			.map((a) => ({ label: a.email_account_name, value: a.name, icon: logoIcon(a) })),
	];
}

function logoIcon(account: EmailAccount) {
	const logo = serviceOf(account).logo;
	if (!logo) return "lucide-mail";
	let icon = logoIcons.get(logo);
	if (!icon) {
		icon = () => h("img", { src: logo, alt: "", class: "object-contain" });
		logoIcons.set(logo, icon);
	}
	return icon;
}

// accounts with a toggle saving, and the value each switch shows until it saves
const saving = reactive(new Map<string, Partial<Record<string, boolean>>>());
function toggle(account: EmailAccount, field: "enable_incoming" | "enable_outgoing", on: boolean) {
	const changes = { [field]: on ? 1 : 0 };
	confirmDefaultsOff(account, changes, async () => {
		// the whole row waits, so its other toggle can't race this save
		saving.set(account.name, { [field]: on });
		try {
			// turning a direction off also clears the account's default for it, on save
			await props.controller.update(account, changes);
		} catch (e) {
			toast.error(saveErrorText(account, e) || __("Couldn't update the email account"));
		} finally {
			saving.delete(account.name);
		}
	});
}

const reconnecting = ref<string>();
async function reconnect(account: EmailAccount, event: MouseEvent) {
	const button = event.currentTarget as HTMLElement;
	reconnecting.value = account.name;
	try {
		await props.controller.reconnect(account);
	} catch (e) {
		toast.error(errorText(e) || __("Couldn't connect. Please try again."));
		reconnecting.value = undefined;
		await nextTick();
		if (document.activeElement === document.body) button.focus();
	}
}

const pending = reactive<{ incoming?: string; outgoing?: string }>({});
async function setDefault(kind: "incoming" | "outgoing", name: string | number | null) {
	const value = name ? String(name) : "";
	if (pending[kind] !== undefined || value === defaultOf(kind)) return;
	pending[kind] = value;
	try {
		await props.controller.setDefault(kind, value || null);
		if (kind === "incoming") {
			toast.success(
				value
					? __("Default incoming account updated")
					: __("Default incoming account cleared")
			);
		} else {
			toast.success(
				value
					? __("Default outgoing account updated")
					: __("Default outgoing account cleared")
			);
		}
	} catch (e) {
		toast.error(errorText(e) || __("Couldn't change the default account"));
	} finally {
		pending[kind] = undefined;
	}
}
</script>
