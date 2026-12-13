<!-- CommentItem whose author can edit or delete it from a ⋯ menu or a right-click. Emits `changed` after a save or a delete. -->
<template>
	<ActionContextMenu :groups="editing ? [] : groups">
		<CommentItem
			:comment="comment"
			:editable="editing"
			:editor-class="editorClass"
			:upload-function="uploadFunction"
			@save="save"
			@discard="editing = false"
		>
			<template v-if="isAuthor" #actions>
				<ActionMenu :groups="groups" :title="__('Comment')" align="end">
					<Button
						variant="ghost"
						icon="lucide-ellipsis"
						:label="__('Comment actions')"
						:loading="busy"
						data-comment-actions
					/>
				</ActionMenu>
			</template>
		</CommentItem>
	</ActionContextMenu>
</template>

<script setup lang="ts">
import { Button, call, dialog, toast } from "frappe-ui";
import { computed, ref } from "vue";
import { translate as __ } from "../../utils/translate";
import ActionContextMenu from "../ActionMenu/ActionContextMenu.vue";
import ActionMenu from "../ActionMenu/ActionMenu.vue";
import type { ActionMenuGroup } from "../ActionMenu/types";
import CommentItem from "./CommentItem.vue";
import { isCommentAuthor } from "./rowActions";
import type { RecordCommentItemProps } from "./types";

const props = defineProps<RecordCommentItemProps>();
const emit = defineEmits<{ changed: [] }>();

const editing = ref(false);
const busy = ref(false);
const isAuthor = computed(() => isCommentAuthor(props.comment, props.user));

const groups = computed<ActionMenuGroup[]>(() =>
	isAuthor.value
		? [
				{
					items: [
						{
							label: __("Edit"),
							icon: "lucide-pencil",
							onClick: () => (editing.value = true),
						},
						{
							label: __("Delete"),
							icon: "lucide-trash-2",
							theme: "red",
							onClick: confirmDelete,
						},
					],
				},
		  ]
		: []
);

async function save(content: string) {
	const saved = await run(
		"frappe.desk.form.utils.update_comment",
		{ content },
		__("Could not save the comment")
	);
	if (saved) editing.value = false;
}

function confirmDelete() {
	dialog.danger({
		title: __("Delete comment?"),
		message: __("This comment will be deleted for everyone. This can't be undone."),
		size: "sm",
		confirmLabel: __("Delete"),
		onConfirm: ({ close }) => {
			close();
			run(
				"frappe.client.delete",
				{ doctype: "Comment" },
				__("Could not delete the comment")
			);
		},
	});
}

async function run(method: string, args: Record<string, unknown>, failure: string) {
	busy.value = true;
	try {
		await call(method, { name: props.comment.data.name, ...args });
		emit("changed");
		return true;
	} catch (error) {
		const messages = (error as { messages?: string[] })?.messages;
		toast.error(messages?.[0] || failure);
		return false;
	} finally {
		busy.value = false;
	}
}
</script>
