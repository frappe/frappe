<!-- EmailItem with Reply and Reply all, which open the record's email writer, then the app's `menu` in a ⋯; a scheduled email has Send now, Edit and Delete there instead of the replies. Right-click opens all of them. Emits `changed` after a scheduled-email action. -->
<template>
	<ActionContextMenu :groups="contextGroups">
		<EmailItem :email="email" :hide-subject="hideSubject">
			<template v-if="replyable || menuGroups.length || $slots.actions" #actions>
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
				<ActionMenu
					v-if="menuGroups.length"
					:groups="menuGroups"
					:title="__('Email')"
					align="end"
				>
					<Button
						variant="ghost"
						icon="lucide-ellipsis"
						:label="__('Email actions')"
						:loading="busy || scheduled.busy.value"
						data-email-actions
					/>
				</ActionMenu>
			</template>
		</EmailItem>
	</ActionContextMenu>
</template>

<script setup lang="ts">
import { Button } from "frappe-ui";
import { computed } from "vue";
import { translate as __ } from "../../utils/translate";
import ActionContextMenu from "../ActionMenu/ActionContextMenu.vue";
import ActionMenu from "../ActionMenu/ActionMenu.vue";
import type { ActionMenuGroup } from "../ActionMenu/types";
import { replyDraft } from "../Composer/RecordEmail/emailReply";
import { openEmail } from "../Composer/RecordEmail/emailStore";
import EmailItem from "./EmailItem.vue";
import { canReply } from "./rowActions";
import { useScheduledEmailActions } from "./scheduledEmail";
import type { RecordEmailItemProps } from "./types";

const props = defineProps<RecordEmailItemProps>();
const emit = defineEmits<{ changed: [] }>();

const replyable = computed(() => canReply(props.email));
const scheduled = useScheduledEmailActions(
	computed(() => ({ email: props.email, doctype: props.doctype, name: props.name })),
	() => emit("changed")
);
const menuGroups = computed(() => [...scheduled.groups.value, ...(props.menu ?? [])]);

const contextGroups = computed<ActionMenuGroup[]>(() => [
	...(replyable.value
		? [
				{
					items: [
						{ label: __("Reply"), icon: "lucide-reply", onClick: () => reply() },
						{
							label: __("Reply all"),
							icon: "lucide-reply-all",
							onClick: () => reply(true),
						},
					],
				},
		  ]
		: []),
	...menuGroups.value,
]);

function reply(all = false) {
	openEmail(props.doctype, props.name, replyDraft(props.email, props.user, all));
}
</script>
