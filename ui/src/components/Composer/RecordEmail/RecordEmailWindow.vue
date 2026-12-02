<!-- The writer for one record: docked in its page or floating on a computer, a BottomSheet on a phone, a pill while minimized. -->
<template>
	<Teleport :to="dock ?? 'body'" :disabled="!dock">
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
				<RecordEmailWriter v-if="ready" :key="revision" v-bind="writerProps">
					<template v-if="$slots.emoji" #emoji="slotProps">
						<slot name="emoji" v-bind="slotProps" />
					</template>
				</RecordEmailWriter>
			</div>
		</BottomSheet>
		<FloatingWindow
			v-else
			v-model:mode="mode"
			:minimizable="false"
			:storageKey="`framework-ui-email-window-${user}`"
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
				<RecordEmailWriter v-if="ready" :key="revision" v-bind="writerProps">
					<template v-if="$slots.emoji" #emoji="slotProps">
						<slot name="emoji" v-bind="slotProps" />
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
			:signature="signature ?? ''"
			@open="minimized = false"
		/>
	</Teleport>
</template>

<script setup lang="ts">
import { computed, inject, ref, watch } from "vue";
import { BottomSheet } from "frappe-ui";
import { FloatingWindow } from "frappe-ui/experimental";
import { usePhone } from "../../../composables/usePhone";
import { sessionUser } from "../../../utils/session";
import { emailDock, emailDraftRevision, emailWriterState } from "./emailStore";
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
const user = hooks.user?.().name ?? sessionUser() ?? "";
const minimized = ref(false);
// The page's dock, unless the writer floats; a phone always takes the BottomSheet.
const dock = computed(() =>
	isPhone.value || emailWriterState.floating ? undefined : emailDock(props.doctype, props.name)
);
const windowMode = computed(() => (dock.value ? "docked" : "floating"));
const mode = ref<"floating" | "minimized" | "docked">(windowMode.value);
const { height: editorHeight, resize: resizeEditor } = useDockedEditorHeight(user);
const record = useEmailRecord(props.doctype, props.name);
const signature = ref<string | null>(hooks.signature ? null : "");
const ready = computed(() => record.ready.value && signature.value !== null);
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
	signature: signature.value ?? "",
	bodyHeight: dock.value && editorHeight.value ? editorHeight.value : undefined,
}));

if (hooks.signature)
	Promise.resolve(hooks.signature()).then(
		(html) => (signature.value = html ?? ""),
		() => (signature.value = "")
	);

// The window restores the mode it last had for the user; the store's placement wins. After the
// window drew the restored mode, so it sees the change back.
watch([mode, windowMode], () => (mode.value = windowMode.value), { flush: "post" });

// Another open of this record brings the minimized writer back up.
watch(
	() => emailWriterState.opens,
	() => (minimized.value = false)
);
</script>
