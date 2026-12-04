<template>
	<Dialog v-model:open="open" :title="__('Connect Gmail')" size="xl">
		<GmailForm
			:controller="controller"
			:client-id="clientId"
			:initial-email="initialEmail"
			:wrong-mailbox="wrongMailbox"
			@manual="(email) => emit('manual', email)"
		/>
	</Dialog>
</template>

<script setup lang="ts">
import { Dialog } from "frappe-ui";
import { translate as __ } from "../../utils/translate";
import GmailForm from "./GmailForm.vue";
import type { EmailAccountsController } from "./types";

defineProps<{
	controller: EmailAccountsController;
	clientId?: string | null;
	initialEmail?: string;
	wrongMailbox?: boolean;
}>();
const emit = defineEmits<{ manual: [email: string] }>();
const open = defineModel<boolean>("open", { default: false });
</script>
