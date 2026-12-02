<!-- Mount once in the app: floats the email writer on the record `openEmailAway` names. -->
<template>
	<RecordEmailWindow
		v-if="emailWriterState.open"
		:key="recordKey"
		:doctype="emailWriterState.doctype"
		:name="emailWriterState.name"
	>
		<template v-if="$slots.emoji" #emoji="slotProps">
			<slot name="emoji" v-bind="slotProps" />
		</template>
	</RecordEmailWindow>
</template>

<script setup lang="ts">
import { computed, provide } from "vue";
import { emailWriterState, openEmailAway } from "./emailStore";
import { EmailComposerHostKey, type EmailComposerHostOptions } from "./hostOptions";
import RecordEmailWindow from "./RecordEmailWindow.vue";

const props = defineProps<EmailComposerHostOptions>();

defineSlots<{
	/** Replaces the writer's emoji button, as with an app's own picker; `insert` puts text at the cursor. */
	emoji?: (props: { insert: (text: string) => void }) => any;
}>();

provide(EmailComposerHostKey, props);

const recordKey = computed(() =>
	JSON.stringify([emailWriterState.doctype, emailWriterState.name])
);

defineExpose({ openEmailAway });
</script>
