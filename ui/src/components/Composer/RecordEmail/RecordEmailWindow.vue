<!-- The writer for one record: docked in its page or floating on a computer, a BottomSheet on a phone, a pill while minimized. -->
<template>
	<Teleport :to="dock?.element ?? 'body'" :disabled="!dock">
		<BottomSheet
			v-if="isPhone"
			:open="!minimized"
			@update:open="(open) => (minimized = !open)"
		>
			<div class="flex h-[80vh] flex-col" data-email-window>
				<EmailWindowHeader
					:doctype="doctype"
					:name="name"
					:title="record.title.value"
					@minimize="minimized = true"
				/>
				<RecordEmailWriter v-if="ready" ref="writer" :key="revision" v-bind="writerProps">
					<template v-if="$slots.emoji" #emoji="slotProps">
						<slot name="emoji" v-bind="slotProps" />
					</template>
					<template v-if="$slots.actions" #actions="slotProps">
						<slot name="actions" v-bind="slotProps" />
					</template>
				</RecordEmailWriter>
			</div>
		</BottomSheet>
		<FloatingWindow
			v-else
			v-model:mode="mode"
			:minimizable="false"
			:storageKey="windowKey"
			class="group/composer pointer-events-auto bg-surface-elevation-2"
			:class="{
				hidden: minimized,
				'min-h-0 shadow-md': dock,
				'[&_[data-email-body]]:max-h-[35vh]': dock && !editorHeight,
			}"
			data-email-window
		>
			<template #header>
				<EmailDockGrip v-if="dock" :height="editorHeight" @resize="resizeEditor" />
				<EmailWindowHeader
					:doctype="doctype"
					:name="name"
					:title="record.title.value"
					:docked="Boolean(dock)"
					@minimize="minimized = true"
				/>
			</template>
			<div class="flex h-full min-h-0 flex-col">
				<RecordEmailWriter v-if="ready" ref="writer" :key="revision" v-bind="writerProps">
					<template v-if="$slots.emoji" #emoji="slotProps">
						<slot name="emoji" v-bind="slotProps" />
					</template>
					<template v-if="$slots.actions" #actions="slotProps">
						<slot name="actions" v-bind="slotProps" />
					</template>
				</RecordEmailWriter>
			</div>
		</FloatingWindow>
		<EmailPill
			v-if="minimized"
			:class="
				!dock &&
				'fixed bottom-[var(--email-pill-bottom,1.5rem)] right-6 z-40 w-80 max-sm:inset-x-4 max-sm:w-auto'
			"
			:doctype="doctype"
			:name="name"
			:title="record.title.value"
			@open="minimized = false"
		>
			<template v-if="dock" #actions>
				<component :is="dock.pillActions" />
			</template>
		</EmailPill>
	</Teleport>
</template>

<script setup lang="ts">
import { computed, inject, nextTick, ref, useTemplateRef, watch } from "vue";
import { BottomSheet } from "frappe-ui";
import { FloatingWindow } from "frappe-ui/experimental";
import { usePhone } from "../../../composables/usePhone";
import { sessionUser } from "../../../utils/session";
import {
	closeEmail,
	emailDock,
	emailDraftRevision,
	emailSignature,
	emailWriterState,
	hasEmailDock,
	isEmailOpenOn,
	loadEmailSignature,
	popOutEmail,
} from "./emailStore";
import { useEmailRecord } from "./emailRecord";
import { useDockedEditorHeight } from "./dockedEditorHeight";
import EmailDockGrip from "./EmailDockGrip.vue";
import EmailPill from "./EmailPill.vue";
import EmailWindowHeader from "./EmailWindowHeader.vue";
import { EmailComposerHostKey } from "./hostOptions";
import RecordEmailWriter from "./RecordEmailWriter.vue";

const props = defineProps<{ doctype: string; name: string }>();

const hooks = inject(EmailComposerHostKey, {});
const isPhone = usePhone();
const user = sessionUser();
const minimized = ref(false);
// The page's dock, unless the writer floats; a phone always takes the BottomSheet.
const dock = computed(() =>
	isPhone.value || emailWriterState.floating ? undefined : emailDock(props.doctype, props.name)
);
// Out of the page only while it shows, so a minimized writer leaves FloatingWindow's one
// detached window to others.
const windowMode = computed(() =>
	emailWriterState.floating && !minimized.value ? "floating" : "docked"
);
const mode = ref<"floating" | "minimized" | "docked">(windowMode.value);
const windowKey = windowStorageKey();
const { height: editorHeight, resize: resizeEditor } = useDockedEditorHeight(user);
const record = useEmailRecord(props.doctype, props.name);
const writer = useTemplateRef<{ uploading: boolean }>("writer");
// Each open reads the signature again, so a changed one shows.
const signatureLoaded = ref(false);
const ready = computed(() => record.ready.value && signatureLoaded.value);
// A draft set from outside the writer, as a failed send does, draws in a fresh editor.
const revision = computed(() => emailDraftRevision(props.doctype, props.name));
// A hook that returns "" leaves the subject to the record's own default.
const subject = computed(
	() =>
		(record.doc.value && hooks.subject?.(props.doctype, record.doc.value)) ||
		record.defaultSubject()
);
const writerProps = computed(() => ({
	doctype: props.doctype,
	name: props.name,
	doc: record.doc.value!,
	subject: subject.value,
	signature: emailSignature(),
	bodyHeight: dock.value && editorHeight.value ? editorHeight.value : undefined,
}));

loadEmailSignature(hooks.signature).then(() => (signatureLoaded.value = true));

watch(windowMode, (value) => (mode.value = value));
// Another window popped out and docked this one, as FloatingWindow lets one out at a time.
watch(mode, (value) => {
	if (value === "docked" && windowMode.value === "floating") minimized.value = true;
});

// The record's page closed. A page that takes its place in the same tick, as a remount does,
// keeps the writer; else a docked writer closes and its draft stays. On a phone, or with a file
// on its way up, the writer pops out instead.
watch(
	() => hasEmailDock(props.doctype, props.name),
	async (onPage) => {
		if (onPage || emailWriterState.floating) return;
		await nextTick();
		const { doctype, name } = props;
		const stays = emailWriterState.floating || hasEmailDock(doctype, name);
		if (stays || !isEmailOpenOn(doctype, name)) return;
		if (isPhone.value || writer.value?.uploading) popOutEmail();
		else closeEmail();
	}
);

// Another open of this record brings the minimized writer back up.
watch(
	() => emailWriterState.opens,
	() => (minimized.value = false)
);

// FloatingWindow restores the mode it stored with the position; the store's placement decides it.
function windowStorageKey() {
	if (!user) return null;
	const key = `framework-ui-email-window-${user}`;
	try {
		const saved = JSON.parse(localStorage.getItem(key) ?? "null");
		if (saved) localStorage.setItem(key, JSON.stringify({ ...saved, mode: windowMode.value }));
	} catch {
		// FloatingWindow reads the same storage and starts from its defaults.
	}
	return key;
}
</script>
