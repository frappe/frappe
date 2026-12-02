<!-- The minimized writer: the writer's avatar and the draft's opening words, or Reply to the record. -->
<template>
	<div
		class="flex items-center gap-1 rounded-6 bg-surface-elevation-2 py-1.5 pl-2 pr-1.5 shadow-md"
		data-email-pill
	>
		<button
			type="button"
			class="flex min-w-0 flex-1 items-center gap-2 text-left text-base text-ink-gray-5"
			@click="emit('open')"
		>
			<Avatar
				:label="user.full_name || user.name"
				:image="user.user_image ?? undefined"
				size="sm"
			/>
			<span v-if="preview" class="truncate text-ink-gray-7">{{ preview }}</span>
			<span v-else class="truncate">{{ __("Reply to {0}", [title]) }}</span>
		</button>
		<Button
			v-if="preview"
			icon="lucide-maximize-2"
			variant="ghost"
			size="sm"
			class="shrink-0"
			:label="__('Open email draft')"
			:tooltip="__('Open email draft')"
			@click="emit('open')"
		/>
		<Button
			icon="lucide-x"
			variant="ghost"
			size="sm"
			class="shrink-0"
			:label="__('Close')"
			:tooltip="__('Close')"
			data-email-pill-close
			@click="closeEmail()"
		/>
	</div>
</template>

<script setup lang="ts">
import { computed, inject } from "vue";
import { Avatar, Button } from "frappe-ui";
import { sessionUser } from "../../../utils/session";
import { translate as __ } from "../../../utils/translate";
import { draftPreview, emptyEmailDraft, hasOwnBody } from "./emailDraft";
import { closeEmail, readEmailDraft } from "./emailStore";
import { EmailComposerHostKey } from "./hostOptions";

const props = defineProps<{ doctype: string; name: string; title: string; signature: string }>();
const emit = defineEmits<{ open: [] }>();

const hooks = inject(EmailComposerHostKey, {});
const user = computed(() => hooks.user?.() ?? { name: sessionUser() ?? "" });
// A body that is only the signature is no draft yet.
const preview = computed(() => {
	const draft = readEmailDraft(props.doctype, props.name);
	const fresh = { ...emptyEmailDraft(), content: props.signature };
	return hasOwnBody(draft, fresh) ? draftPreview(draft.content) : "";
});
</script>
