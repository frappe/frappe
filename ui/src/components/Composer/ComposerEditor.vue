<template>
	<div class="flex h-full min-h-0 flex-col">
		<Editor
			ref="editorRef"
			v-model="body"
			:extensions="extensions"
			:placeholder="placeholder"
			:upload-function="uploadFunction"
		>
			<template #default>
				<div
					class="flex min-h-0 flex-1 flex-col"
					@keydown.ctrl.enter.capture.stop="submit"
					@keydown.meta.enter.capture.stop="submit"
					@keydown.esc.stop="onEscape"
					@keydown.ctrl.a.stop="selectAll"
					@keydown.meta.a.stop="selectAll"
					@keydown.delete="onDeleteAcrossQuote"
					@keydown.backspace="onDeleteAcrossQuote"
				>
					<slot name="top" />

					<EditorTableMenu />

					<div
						class="composer-body flex max-h-[50vh] min-h-0 flex-1 flex-col overflow-y-auto px-3 pb-2.5"
					>
						<EditorContent
							class="prose-sm max-w-full flex-1 pb-8 pt-4 [&_p.reply-to-content]:hidden"
						/>
						<!--
							Quoted reply lives outside the editor: tiptap parses HTML into its
							schema and drops what it can't represent, which mangles email tables
							and inline styling. A sibling contenteditable preserves the original;
							appended back on send.
						-->
						<details
							v-if="quotedContent"
							class="mb-2"
							:open="isQuoteExpanded"
							@toggle="onQuoteToggle"
						>
							<summary
								class="w-fit cursor-pointer select-none rounded-4 px-1 text-sm font-bold leading-[1.15] text-ink-gray-5 bg-surface-gray-2 list-none [&::-webkit-details-marker]:hidden"
							>
								•••
							</summary>
							<div
								ref="quotedContentRef"
								contenteditable="true"
								class="prose mx-1 my-2 !max-w-full border-s-4 border-outline-gray-2 ps-4 text-sm focus:outline-none"
								@input="onQuotedInput"
							/>
						</details>
					</div>

					<div class="mt-auto">
						<!-- The row grows in with the first chip and collapses with the last, so the
						     composer's height changes smoothly; the group animates the chips between. -->
						<Transition
							:enter-active-class="ROW_ENTER"
							:enter-from-class="ROW_HIDDEN"
							:leave-active-class="ROW_LEAVE"
							:leave-to-class="ROW_HIDDEN"
						>
							<div v-if="attachments.length" class="grid grid-rows-[1fr]">
								<div class="min-h-0">
									<div class="flex flex-wrap gap-2 py-2">
										<slot
											name="attachments"
											v-bind="{ attachments, remove: removeAttachment }"
										>
											<TransitionGroup
												:enter-active-class="CHIP_ENTER"
												:enter-from-class="CHIP_HIDDEN"
												:leave-active-class="CHIP_LEAVE"
												:leave-to-class="CHIP_HIDDEN"
											>
												<Button
													v-for="attachment in attachments"
													:key="attachment.file_url"
													theme="gray"
													variant="outline"
													:label="attachment.file_name"
													:title="attachment.file_name"
													class="min-w-0 max-w-36"
												>
													<template #prefix>
														<LucidePaperclip
															class="size-3.5 shrink-0"
														/>
													</template>
													<template #suffix>
														<span
															class="lucide-x size-3.5 cursor-pointer shrink-0"
															@click.self.stop="
																removeAttachment(attachment)
															"
														/>
													</template>
												</Button>
											</TransitionGroup>
										</slot>
									</div>
								</div>
							</div>
						</Transition>

						<!-- Host content pinned above the utilities row, e.g. actions staged for send. -->
						<slot name="footer" />

						<div
							class="flex items-center justify-between gap-2 border-t border-outline-gray-1 pl-[22px] pr-5 py-1.5"
						>
							<!-- Puts the first icon's ink as far from the edge as Send's right edge. -->
							<div class="-ml-3.5 overflow-hidden" style="max-width: 70%">
								<!-- p-0.5 keeps button focus rings from being clipped by overflow-x-auto. -->
								<div
									ref="toolbarScroller"
									:style="toolbarFadeMask"
									class="ml-1 flex items-center gap-1 overflow-x-auto p-0.5 [scrollbar-width:none] [&::-webkit-scrollbar]:hidden"
								>
									<Button
										v-if="uploadFunction"
										variant="ghost"
										size="xs"
										:icon="LucidePaperclip"
										aria-label="Attach file"
										class="shrink-0"
										:loading="isUploading"
										:disabled="attachments.length >= maxAttachments"
										@click="attachInput?.click()"
									/>
									<input
										ref="attachInput"
										type="file"
										class="hidden"
										:accept="allowedFileTypes?.join(',')"
										@change="onAttachPicked"
									/>
									<slot
										name="actions"
										v-bind="{ addAttachment, setUploading }"
									/>
									<!-- Same divider the menu uses between its own sections. -->
									<span
										v-if="uploadFunction || $slots.actions"
										class="mx-1 h-3.5 w-px shrink-0 bg-surface-gray-3"
										aria-hidden="true"
									/>
									<EditorFixedMenu :items="toolbar" />
								</div>
							</div>
							<div class="flex shrink-0 items-center gap-2">
								<Button v-if="!isEmpty" size="xs" label="Discard" @click="reset" />
								<!-- The spinner trails the label; Button's own `loading` would lead it. -->
								<Button
									variant="solid"
									size="xs"
									:label="submitLabel"
									:disabled="isDisabled"
									:icon-right="submitting ? Spinner : undefined"
									:class="{ 'pointer-events-none': submitting }"
									:aria-busy="submitting || undefined"
									@click="submit"
								/>
							</div>
						</div>
					</div>
				</div>
			</template>
		</Editor>
	</div>
</template>

<script setup lang="ts">
import { computed, nextTick, reactive, ref, useTemplateRef, watch } from "vue";
import { useEventListener, useResizeObserver } from "@vueuse/core";
import { Button, Spinner, toast } from "frappe-ui";
import LucidePaperclip from "~icons/lucide/paperclip";
import {
	Editor,
	EditorContent,
	EditorFixedMenu,
	EditorTableMenu,
	RichTextKit,
} from "frappe-ui/editor";
import { sanitizeHtml } from "../../utils/sanitize";
import { isAllowedType } from "../FileUpload/useUploader";
import type { ComposerEditorProps, CoreSubmitPayload, UploadedFile } from "./types";
import { fullToolbar } from "./toolbar";

const props = withDefaults(defineProps<ComposerEditorProps>(), {
	placeholder: "Type your message…",
	submitLabel: "Send",
	maxAttachments: 10,
	toolbar: () => fullToolbar,
});

const emit = defineEmits<{
	/** Only on explicit chip removal (so the host deletes server-side); not on reset/send. */
	"remove-attachment": [file: UploadedFile];
	/** Host runs the send and calls `reset()` itself when done. */
	submit: [payload: CoreSubmitPayload];
}>();

const editorRef = ref<InstanceType<typeof Editor> | null>(null);
const editor = computed(() => editorRef.value?.editor);

// Edge fades track scroll position so each side fades only while clipped.
const toolbarScroller = useTemplateRef<HTMLElement>("toolbarScroller");
const toolbarArrived = reactive({ left: true, right: true });
// measured on resize too: a row that mounts hidden or narrows overflows without scrolling
function measureToolbar() {
	const row = toolbarScroller.value;
	if (!row) return;
	toolbarArrived.left = row.scrollLeft <= 0;
	toolbarArrived.right = row.scrollLeft + row.clientWidth >= row.scrollWidth - 1;
}
useEventListener(toolbarScroller, "scroll", measureToolbar, { passive: true });
useResizeObserver(toolbarScroller, measureToolbar);
// A mask fades the icons themselves, so it matches whatever surface the composer sits on.
const toolbarFadeMask = computed(() => {
	const left = toolbarArrived.left ? "black 0" : "transparent 0, black 2rem";
	const right = toolbarArrived.right
		? "black 100%"
		: "black calc(100% - 2rem), transparent 100%";
	const mask = `linear-gradient(to right, ${left}, ${right})`;
	return { maskImage: mask, WebkitMaskImage: mask };
});

const mentionItems = computed(() =>
	(props.mentions ?? []).map((option) => ({
		value: option.value,
		label: option.label,
	}))
);

// Built once so the editor isn't torn down on change; reactive bits thread in via
// getters. Host extensions land after RichTextKit so they can override its defaults.
const extensions = [
	RichTextKit.configure({
		heading: { levels: [2, 3, 4, 5, 6] },
		mention: { items: () => mentionItems.value },
		// Server sanitizing drops iframes, so a pasted URL would turn into an embed that is lost on send.
		iframe: false,
	}),
	...(props.extensions ?? []),
];

const body = defineModel<string>("body", { default: "" });

// Quoted reply, kept out of the editor body and appended back on send.
const quotedContent = defineModel<string | null>("quoted", { default: null });
const quotedContentRef = ref<HTMLElement | null>(null);
const isQuoteExpanded = ref(false);

// Keep the ref in step with native user toggles, or `:open` silently no-ops later.
function onQuoteToggle(event: Event) {
	isQuoteExpanded.value = (event.target as HTMLDetailsElement).open;
}

// Native Ctrl/Cmd+A only spans one contenteditable; stretch it across body + quote.
function selectAll(event: KeyboardEvent) {
	const editorDom = editor.value?.view?.dom as HTMLElement | undefined;
	const quotedEl = quotedContentRef.value;
	const selection = window.getSelection();
	const active = document.activeElement;
	if (!selection || !editorDom) return;
	if (!editorDom.contains(active) && !quotedEl?.contains(active)) return;

	// Reveal the quote only once we know the selection will span it.
	isQuoteExpanded.value = true;
	event.preventDefault();
	editor.value?.commands?.selectAll();
	selection.removeAllRanges();
	const range = document.createRange();
	if (quotedEl) {
		range.setStartBefore(editorDom);
		range.setEndAfter(quotedEl);
	} else {
		range.selectNodeContents(editorDom);
	}
	selection.addRange(range);
}

// After a select-all spanning both editables, delete clears both.
function onDeleteAcrossQuote(event: KeyboardEvent) {
	const selection = window.getSelection();
	const quotedEl = quotedContentRef.value;
	const editorDom = editor.value?.view?.dom as HTMLElement | undefined;
	if (!selection || selection.isCollapsed || !quotedEl || !editorDom) return;

	if (selection.containsNode(editorDom, true) && selection.containsNode(quotedEl, true)) {
		event.preventDefault();
		editor.value?.commands?.clearContent();
		body.value = "";
		quotedContent.value = null;
		selection.removeAllRanges();
	}
}

function onQuotedInput() {
	const html = quotedContentRef.value?.innerHTML ?? "";
	quotedContent.value = isContentEmpty(html) ? null : html;
}

// Paint the quoted block when the model changes from outside; user edits no-op.
watch(
	quotedContent,
	(next) => {
		if (!next) return;
		nextTick(() => {
			const el = quotedContentRef.value;
			if (el && el.innerHTML !== next) el.innerHTML = sanitizeHtml(next);
		});
	},
	{ immediate: true }
);

/** Body plus the quoted reply, appended as a blockquote at send time. */
function buildMessage() {
	const quoted = quotedContentRef.value?.innerHTML;
	return quoted
		? `${body.value}<p class="reply-to-content"></p><blockquote>${quoted}</blockquote>`
		: body.value;
}

const attachments = ref<UploadedFile[]>([]);
const CHIP_ENTER = "transition duration-150 ease-out motion-reduce:transition-none";
const CHIP_LEAVE = "transition duration-100 ease-in motion-reduce:transition-none";
const CHIP_HIDDEN = "scale-90 opacity-0";
// Height animates through grid rows (0fr ↔ 1fr), which needs no measured height.
const ROW_ENTER =
	"overflow-hidden transition-[grid-template-rows,opacity] duration-200 ease-in-out motion-reduce:transition-none";
const ROW_LEAVE =
	"overflow-hidden transition-[grid-template-rows,opacity] duration-200 ease-in-out motion-reduce:transition-none";
const ROW_HIDDEN = "!grid-rows-[0fr] opacity-0";
const isUploading = ref(false);
function addAttachment(file: UploadedFile) {
	if (attachments.value.length >= props.maxAttachments) {
		toast.error(`Attachment limit reached (${props.maxAttachments}).`);
		return;
	}
	attachments.value.push(file);
}

function setUploading(value: boolean) {
	isUploading.value = value;
}

const attachInput = useTemplateRef<HTMLInputElement>("attachInput");

// Bumped by reset() so a late-arriving upload can't re-add a discarded file.
let uploadEpoch = 0;

async function onAttachPicked(event: Event) {
	const input = event.target as HTMLInputElement;
	const file = input.files?.[0];
	// Reset so picking the same file again still fires `change`.
	input.value = "";
	if (!file || !props.uploadFunction) return;
	// `accept` only filters the picker, which the user can switch to all files.
	if (props.allowedFileTypes && !isAllowedType(file, props.allowedFileTypes)) {
		toast.error(`"${file.name}" was skipped — file type not allowed.`);
		return;
	}
	const epoch = uploadEpoch;
	isUploading.value = true;
	try {
		const uploaded = await props.uploadFunction(file);
		if (epoch !== uploadEpoch) return;
		addAttachment({
			name: uploaded.name ?? uploaded.file_url,
			file_name: uploaded.file_name,
			file_url: uploaded.file_url,
			file_type: uploaded.file_type ?? "",
			file_size: uploaded.file_size,
		});
	} catch {
		if (epoch === uploadEpoch) toast.error("Failed to upload the attachment.");
	} finally {
		if (epoch === uploadEpoch) isUploading.value = false;
	}
}

function removeAttachment(file: UploadedFile) {
	attachments.value = attachments.value.filter((a) => a !== file);
	emit("remove-attachment", file);
}

// Sendable = body or attachment (a quoted reply alone isn't); never mid-upload.
const isDisabled = computed(
	() => (isContentEmpty(body.value) && !attachments.value.length) || isUploading.value
);

const isEmpty = computed(
	() => isContentEmpty(body.value) && !attachments.value.length && !quotedContent.value
);

function isContentEmpty(content: string) {
	if (!content) return true;
	const doc = new DOMParser().parseFromString(content, "text/html");
	if (doc.querySelector("img, video, iframe, embed, object")) return false;
	return (doc.body.textContent ?? "").trim().length === 0;
}

function focus() {
	setTimeout(() => editor.value?.commands?.focus("start"), 0);
}

// The shortcut reaches here directly, so the in-flight guard has to live here
// too, not only on the button.
function submit() {
	if (isDisabled.value || props.submitting) return;
	emit("submit", { body: buildMessage(), attachments: attachments.value });
}

// An editor popup (mention list, etc.) that handled Esc marks it via preventDefault.
function onEscape(event: KeyboardEvent) {
	if (!event.defaultPrevented) reset();
}

function reset() {
	uploadEpoch++;
	isUploading.value = false;
	body.value = "";
	attachments.value = [];
	quotedContent.value = null;
	isQuoteExpanded.value = false;
	focus();
}

defineExpose({ editor, focus, reset, submit });
</script>

<style>
/* Keep the placeholder while focused, like an input, until the user types. */
.composer-body .ProseMirror-focused p.is-editor-empty::before {
	content: attr(data-placeholder);
	float: inline-start;
	color: var(--ink-gray-4);
	pointer-events: none;
	height: 0;
}
</style>
