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
		<template v-if="$slots.actions" #actions="slotProps">
			<slot name="actions" v-bind="slotProps" />
		</template>
	</RecordEmailWindow>
</template>

<script setup lang="ts">
import { computed, provide } from "vue";
import { emailWriterState, loadEmailSignature } from "./emailStore";
import { EmailComposerHostKey, type EmailComposerHostOptions } from "./hostOptions";
import RecordEmailWindow from "./RecordEmailWindow.vue";

const props = defineProps<EmailComposerHostOptions>();

defineSlots<{
	/** Replaces the writer's emoji button, as with an app's own picker; `insert` puts text at the cursor. */
	emoji?: (props: { insert: (text: string) => void }) => any;
	/** The app's own buttons after the emoji button; `insert` puts text at the cursor, sending nothing to telemetry. */
	actions?: (props: { insert: (text: string) => void }) => any;
}>();

provide(EmailComposerHostKey, props);
// Read now, so a page's draft check leaves the signature out before the writer first opens.
void loadEmailSignature(props.signature);

const recordKey = computed(() =>
	JSON.stringify([emailWriterState.doctype, emailWriterState.name])
);
</script>
