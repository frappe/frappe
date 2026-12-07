<!-- EmailItem with Reply and Reply all, which open the record's email writer, then the app's `menu` in a ⋯. Right-click opens all of them. -->
<template>
	<ActionContextMenu :groups="contextGroups">
		<EmailItem :email="email" :hide-subject="hideSubject">
			<template v-if="replyable || menu?.length || $slots.actions" #actions>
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
				<ActionMenu v-if="menu?.length" :groups="menu" :title="__('Email')" align="end">
					<Button
						variant="ghost"
						icon="lucide-ellipsis"
						:label="__('Email actions')"
						:loading="busy"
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
import type { RecordEmailItemProps } from "./types";

const props = defineProps<RecordEmailItemProps>();

const replyable = computed(() => canReply(props.email));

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
	...(props.menu ?? []),
]);

function reply(all = false) {
	openEmail(props.doctype, props.name, replyDraft(props.email, props.user, all));
}
</script>
