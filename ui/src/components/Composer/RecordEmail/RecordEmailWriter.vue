<!-- A record's email over its draft: header rows, body, then templates, attach, text tools and Send with schedule. -->
<template>
	<Editor
		ref="editor"
		v-model="content"
		:extensions="extensions"
		:placeholder="__('Hi John, \n\nCan you please provide more details on this...')"
		:upload-function="upload"
	>
		<div
			class="flex min-h-0 w-full flex-1 flex-col"
			data-email-writer
			@keydown.ctrl.enter.capture.stop="send()"
			@keydown.meta.enter.capture.stop="send()"
		>
			<div class="flex flex-col gap-1 pb-2">
				<div
					v-if="choice.senders.length > 1"
					class="mx-4 flex min-h-8 items-baseline gap-3"
				>
					<span :class="labelClass">{{ __("From") }}</span>
					<ActionMenu :groups="senderGroups" :title="__('From')" align="start">
						<Button
							variant="ghost"
							iconRight="lucide-chevron-down"
							class="-ml-2 min-w-0"
							:aria-label="__('From: {0}', [from])"
							data-email-from
						>
							<span class="flex min-w-0 gap-1">
								<span v-if="fromAccount?.label" class="truncate text-ink-gray-8">
									{{ fromAccount.label }}
								</span>
								<span class="truncate text-ink-gray-5">&lt;{{ from }}&gt;</span>
							</span>
						</Button>
					</ActionMenu>
				</div>
				<div class="mx-4 flex min-h-8 items-start gap-3">
					<span :class="labelClass">{{ __("To") }}</span>
					<RecipientSelect
						v-model="to"
						class="min-w-0 flex-1 py-1 [&_input]:min-w-12"
						:search="search"
					/>
					<div class="flex gap-1.5 py-0.5">
						<Button
							:label="__('Cc')"
							variant="ghost"
							:class="
								showCc
									? '!bg-surface-gray-4 hover:bg-surface-gray-3'
									: '!text-ink-gray-4'
							"
							@click="showCc = !showCc"
						/>
						<Button
							:label="__('Bcc')"
							variant="ghost"
							:class="
								showBcc
									? '!bg-surface-gray-4 hover:bg-surface-gray-3'
									: '!text-ink-gray-4'
							"
							@click="showBcc = !showBcc"
						/>
					</div>
				</div>
				<div v-if="showCc" class="mx-4 flex min-h-8 items-start gap-3">
					<span :class="labelClass">{{ __("Cc") }}</span>
					<RecipientSelect
						v-model="cc"
						class="min-w-0 flex-1 py-1 [&_input]:min-w-12"
						:search="search"
					/>
				</div>
				<div v-if="showBcc" class="mx-4 flex min-h-8 items-start gap-3">
					<span :class="labelClass">{{ __("Bcc") }}</span>
					<RecipientSelect
						v-model="bcc"
						class="min-w-0 flex-1 py-1 [&_input]:min-w-12"
						:search="search"
					/>
				</div>
				<div class="mx-4 flex min-h-8 items-baseline gap-3">
					<span :class="labelClass">{{ __("Subject") }}</span>
					<input
						v-model="subject"
						:aria-label="__('Subject')"
						class="h-8 flex-1 border-none bg-transparent px-0 py-0 text-base text-ink-gray-9 focus:border-none focus:!shadow-none focus-visible:!ring-0"
						data-email-subject
					/>
				</div>
			</div>
			<EditorContent
				class="prose-sm mx-4 min-h-28 max-w-none overflow-y-auto border-t border-outline-gray-2 py-3"
				:class="bodyHeight ? 'flex-none' : 'flex-1'"
				:style="bodyHeight ? { height: `${bodyHeight}px` } : undefined"
				data-email-body
			/>
			<details v-if="quoted" class="mx-4 mb-2">
				<summary
					class="w-fit cursor-pointer select-none list-none rounded-4 bg-surface-gray-2 px-1 text-sm font-bold leading-[1.15] text-ink-gray-5 [&::-webkit-details-marker]:hidden"
				>
					•••
				</summary>
				<!-- sanitizeHtml (DOMPurify) cleans the quote before it renders -->
				<div
					class="prose prose-sm my-2 !max-w-full border-s-4 border-outline-gray-2 ps-4"
					v-html="sanitizeHtml(quoted)"
				/>
			</details>
			<EditorTableMenu />
			<div class="flex flex-col gap-2">
				<div
					v-if="unsubscribed.length"
					role="status"
					class="mx-4 flex items-center gap-2 rounded-6 bg-surface-gray-2 px-3 py-2 text-sm text-ink-gray-7"
					data-email-unsubscribed
				>
					<span
						class="lucide-info size-4 shrink-0 text-ink-amber-5"
						aria-hidden="true"
					/>
					{{ unsubscribedNote }}
				</div>
				<div v-if="attachments.length" class="flex flex-wrap gap-2 px-4">
					<Button
						v-for="file in attachments"
						:key="file.file_url"
						:label="file.file_name"
						theme="gray"
						variant="outline"
						:iconLeft="fileIcon(file.file_name)"
						data-email-attachment
					>
						<template #suffix>
							<span
								class="lucide-x h-3.5"
								:aria-label="__('Remove {0}', [file.file_name])"
								@click.stop="forget(file)"
							/>
						</template>
					</Button>
				</div>
				<div class="flex flex-col gap-1.5 px-2.5 pb-3">
					<EditorFixedMenu
						v-if="showTextTools"
						class="overflow-x-auto border-b border-outline-gray-1 pb-1.5"
						:items="fullToolbar"
					/>
					<div class="flex items-center justify-between gap-2">
						<div class="flex items-center gap-1">
							<Button
								variant="ghost"
								icon="lucide-layout-template"
								:label="__('Insert Email Template')"
								:tooltip="__('Insert Email Template')"
								data-email-templates
								@click="openTemplates"
							/>
							<Button
								variant="ghost"
								icon="lucide-paperclip"
								:label="__('Attach a File')"
								:tooltip="__('Attach a File')"
								:loading="attaching"
								@click="fileInput?.click()"
							/>
							<input
								ref="fileInput"
								type="file"
								class="hidden"
								@change="onFilePicked"
							/>
							<Button
								variant="ghost"
								icon="lucide-case-sensitive"
								:class="{ '!bg-surface-gray-3': showTextTools }"
								:aria-pressed="showTextTools"
								:label="showTextTools ? __('Hide text tools') : __('Text tools')"
								:tooltip="showTextTools ? __('Hide text tools') : __('Text tools')"
								@click="showTextTools = !showTextTools"
							/>
							<slot name="emoji" :insert="insertEmoji">
								<Button
									variant="ghost"
									icon="lucide-smile"
									:label="__('Insert Emoji')"
									:tooltip="__('Insert Emoji')"
									@click="insert(':')"
								/>
							</slot>
							<slot name="actions" :insert="insert" />
						</div>
						<div class="flex items-center gap-2">
							<Button
								v-if="isPhone"
								variant="ghost"
								icon="lucide-trash-2"
								:label="__('Discard')"
								:tooltip="__('Discard')"
								data-email-discard
								@click="discard"
							/>
							<Button
								v-else
								:label="__('Discard')"
								data-email-discard
								@click="discard"
							/>
							<div class="flex">
								<Button
									variant="solid"
									:class="{ 'rounded-r-none': canSchedule }"
									:label="isPhone ? __('Send') : `${__('Send')} (${shortcut})`"
									:disabled="!canSend"
									data-email-send
									@click="send()"
								/>
								<ScheduleSendMenu
									v-if="canSchedule"
									:disabled="!canSend"
									@schedule="send"
								/>
							</div>
						</div>
					</div>
				</div>
			</div>
		</div>
	</Editor>
	<EmailTemplatePicker
		v-model:open="pickingTemplate"
		:templates="templates"
		:creatable="Boolean(hooks.createTemplate)"
		@apply="applyTemplate"
		@create="createTemplate"
	/>
</template>

<script setup lang="ts">
import { computed, inject, onMounted, ref, useTemplateRef, watch } from "vue";
import { Button, toast } from "frappe-ui";
import {
	Editor,
	EditorContent,
	EditorFixedMenu,
	EditorTableMenu,
	RichTextKit,
} from "frappe-ui/editor";
import ActionMenu from "../../ActionMenu/ActionMenu.vue";
import { usePhone } from "../../../composables/usePhone";
import { useTelemetry } from "../../../telemetry";
import { sanitizeHtml } from "../../../utils/sanitize";
import { sessionUser } from "../../../utils/session";
import { translate as __ } from "../../../utils/translate";
import RecipientSelect from "../EmailComposer/RecipientSelect.vue";
import { fullToolbar } from "../toolbar";
import { emptyEmailDraft, hasOwnBody, type EmailDraft } from "./emailDraft";
import { postEmail, type EmailSchedule } from "./emailPost";
import { chooseSender, searchRecipients, type SenderChoice } from "./emailSenders";
import { closeEmail, emailWriterState, takeTemplatesAsk } from "./emailStore";
import {
	cachedEmailTemplates,
	listEmailTemplates,
	renderEmailTemplate,
	type EmailTemplateOption,
} from "./emailTemplates";
import EmailTemplatePicker from "./EmailTemplatePicker.vue";
import { EmailComposerHostKey } from "./hostOptions";
import ScheduleSendMenu from "./ScheduleSendMenu.vue";
import { systemZone } from "./scheduleSlots";
import { useEmailDraft } from "./useEmailDraft";
import { useUnsubscribed } from "./useUnsubscribed";

const props = defineProps<{
	doctype: string;
	name: string;
	/** The record's fields, which templates render with. */
	doc: Record<string, any>;
	/** What a new email's subject starts as. */
	subject: string;
	/** What a new email's body starts as. */
	signature?: string;
	/** The body's height in pixels, as the docked writer's grip sets it; without it, the body fills the writer. */
	bodyHeight?: number;
}>();

defineSlots<{
	/** Replaces the emoji button; `insert` puts text at the cursor. */
	emoji?: (props: { insert: (text: string) => void }) => any;
	/** The app's own buttons after the emoji button; `insert` puts text at the cursor, sending nothing to telemetry. */
	actions?: (props: { insert: (text: string) => void }) => any;
}>();

const hooks = inject(EmailComposerHostKey, {});
const isPhone = usePhone();
const { capture } = useTelemetry();
const labelClass = "shrink-0 text-base leading-8 text-ink-gray-5";
const shortcut = /Mac|iPhone|iPad/.test(navigator.platform) ? "⌘⏎" : "Ctrl+⏎";
const extensions = [
	RichTextKit.configure({ heading: { levels: [2, 3, 4, 5, 6] }, iframe: false }),
];

function fresh(): EmailDraft {
	return { ...emptyEmailDraft(), subject: props.subject, content: props.signature ?? "" };
}

const {
	from,
	to,
	cc,
	bcc,
	subject,
	content,
	quoted,
	attachments,
	upload,
	uploading,
	attach,
	forget,
	discard: discardDraft,
	draft,
} = useEmailDraft(props.doctype, props.name, fresh);

const editor = useTemplateRef<{ editor?: any }>("editor");
const fileInput = useTemplateRef<HTMLInputElement>("fileInput");
const showCc = ref(cc.value.length > 0);
const showBcc = ref(bcc.value.length > 0);
const showTextTools = ref(false);
const attaching = ref(false);
const pickingTemplate = ref(false);
const templates = ref<EmailTemplateOption[]>([]);
// A writer posts once; the post closes it, and a reopen draws a new one.
const sent = ref(false);
const choice = ref<SenderChoice>({ senders: [], from: from.value });
const search = hooks.searchRecipients ?? searchRecipients;
// Without the site's zone a scheduled time would go out at the wrong hour.
const canSchedule = Boolean(systemZone());

const fromAccount = computed(() => choice.value.senders.find((one) => one.email === from.value));
const senderGroups = computed(() => [
	{
		items: choice.value.senders.map((sender) => ({
			label: sender.label || sender.email,
			suffix: sender.label ? sender.email : undefined,
			onClick: () => (from.value = sender.email),
		})),
	},
]);
const { unsubscribed, checking } = useUnsubscribed(
	props.doctype,
	props.name,
	() => [...new Set([...to.value, ...cc.value, ...bcc.value].map((one) => one.email))],
	hooks.unsubscribed
);
// Never mid-upload: the file would go missing from the email.
const canSend = computed(
	() =>
		!uploading.value &&
		!checking.value &&
		!unsubscribed.value.length &&
		to.value.length > 0 &&
		hasOwnBody(draft(), fresh().content)
);

defineExpose({ uploading });

const unsubscribedNote = computed(() => {
	const emails = new Intl.ListFormat(undefined).format(unsubscribed.value);
	return unsubscribed.value.length === 1
		? __(
				"{0} unsubscribed from emails for this record, so this address won't receive this email.",
				[emails]
		  )
		: __(
				"{0} unsubscribed from emails for this record, so these addresses won't receive this email.",
				[emails]
		  );
});

// An opted-out address in a hidden Cc or Bcc row shows, so it can be removed.
watch(unsubscribed, (emails) => {
	const gone = new Set(emails.map((email) => email.toLowerCase()));
	const has = (list: typeof cc.value) => list.some((one) => gone.has(one.email.toLowerCase()));
	if (has(cc.value)) showCc.value = true;
	if (has(bcc.value)) showBcc.value = true;
});

onMounted(() => {
	editor.value?.editor?.commands.focus("start");
	void loadSenders();
});

async function loadSenders() {
	if (!hooks.senders) return;
	try {
		choice.value = chooseSender(await hooks.senders(), sessionUser() ?? "", from.value);
		from.value = choice.value.from;
	} catch {
		// Unread, the server picks the sender when the email goes.
	}
}

function insert(text: string) {
	editor.value?.editor?.chain().focus().insertContent(text).run();
}

function insertEmoji(emoji: string) {
	insert(emoji);
	capture("emoji_inserted_in_email", { emoji });
}

// `openEmailTemplates` asks before or after this writer mounts. After the render, so a writer
// that a new draft replaces leaves the ask to the new one.
watch(
	() => emailWriterState.templatesAsked,
	() => {
		if (takeTemplatesAsk(props.doctype, props.name)) openTemplates();
	},
	{ immediate: true, flush: "post" }
);

// The last list shows at once; each open reads it again, so a new template shows up.
async function openTemplates() {
	templates.value = cachedEmailTemplates(props.doctype) ?? [];
	pickingTemplate.value = true;
	try {
		templates.value = await listEmailTemplates(props.doctype);
	} catch {
		toast.error(__("Could not load the email templates"));
	}
}

async function applyTemplate(template: string) {
	pickingTemplate.value = false;
	try {
		const rendered = await renderEmailTemplate(template, props.doc, from.value);
		if (rendered.subject) subject.value = rendered.subject;
		if (rendered.message) content.value = rendered.message;
		capture("email_template_applied", { doctype: props.doctype });
	} catch {
		toast.error(__("Could not apply the template {0}", [template]));
	}
}

function createTemplate() {
	pickingTemplate.value = false;
	hooks.createTemplate?.(props.doctype);
}

async function onFilePicked(event: Event) {
	const input = event.target as HTMLInputElement;
	const file = input.files?.[0];
	input.value = "";
	if (!file) return;
	attaching.value = true;
	try {
		await attach(file);
	} catch {
		toast.error(__("Could not attach {0}", [file.name]));
	} finally {
		attaching.value = false;
	}
}

function fileIcon(fileName: string) {
	if (/\.(png|jpe?g|gif|webp|svg)$/i.test(fileName)) return "lucide-file-image";
	if (/\.(pdf|txt|docx?)$/i.test(fileName)) return "lucide-file-text";
	if (/\.(csv|xlsx?)$/i.test(fileName)) return "lucide-file-spreadsheet";
	return "lucide-file";
}

function discard() {
	discardDraft();
	closeEmail();
}

// The quote goes under the body as desk v1 sends it.
function message() {
	if (!quoted.value) return content.value;
	return `${content.value}<p class="reply-to-content"></p><blockquote>${quoted.value}</blockquote>`;
}

function send(schedule?: EmailSchedule) {
	if (sent.value || !canSend.value) return;
	sent.value = true;
	void postEmail(props.doctype, props.name, draft(), message(), { schedule, hooks });
}
</script>
