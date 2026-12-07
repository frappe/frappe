<!-- EmailItem with Reply and Reply all, which open the record's email writer. An app's own actions follow them. -->
<template>
	<EmailItem :email="email" :hide-subject="hideSubject">
		<template v-if="replyable || $slots.actions" #actions>
			<template v-if="replyable">
				<Button
					variant="ghost"
					icon="lucide-reply"
					:label="__('Reply')"
					:tooltip="__('Reply')"
					data-email-reply
					@click="reply()"
				/>
				<Button
					variant="ghost"
					icon="lucide-reply-all"
					:label="__('Reply all')"
					:tooltip="__('Reply all')"
					data-email-reply-all
					@click="reply(true)"
				/>
			</template>
			<slot name="actions" :email="email" />
		</template>
	</EmailItem>
</template>

<script setup lang="ts">
import { Button } from "frappe-ui";
import { computed } from "vue";
import { translate as __ } from "../../utils/translate";
import { replyDraft } from "../Composer/RecordEmail/emailReply";
import { openEmail } from "../Composer/RecordEmail/emailStore";
import EmailItem from "./EmailItem.vue";
import { canReply } from "./rowActions";
import type { RecordEmailItemProps } from "./types";

const props = defineProps<RecordEmailItemProps>();

const replyable = computed(() => canReply(props.email));

function reply(all = false) {
	openEmail(props.doctype, props.name, replyDraft(props.email, props.user, all));
}
</script>
