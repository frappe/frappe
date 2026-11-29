<template>
	<Dropdown :options="options">
		<Button
			variant="ghost"
			size="xs"
			:label="__('List')"
			:tooltip="__('List')"
			class="aria-pressed:bg-surface-gray-3"
			:aria-pressed="kind !== null"
		>
			<template #icon>
				<component
					:is="kind === 'ordered' ? LucideListOrdered : LucideList"
					class="size-3.5"
				/>
			</template>
		</Button>
	</Dropdown>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from "vue";
import { Button, Dropdown } from "frappe-ui";
import { BulletList, OrderedList, type TiptapEditor } from "frappe-ui/editor";
import LucideList from "~icons/lucide/list";
import LucideListOrdered from "~icons/lucide/list-ordered";
import { translate as __ } from "../../../utils/translate";
import { runInEditor } from "./runInEditor";

/** Bulleted and numbered lists behind one button whose icon follows the active list. */
const props = defineProps<{ editor: TiptapEditor }>();

const kind = ref<"bullet" | "ordered" | null>(null);

function readKind() {
	if (props.editor.isActive("orderedList")) kind.value = "ordered";
	else if (props.editor.isActive("bulletList")) kind.value = "bullet";
	else kind.value = null;
}

onMounted(() => {
	readKind();
	props.editor.on("transaction", readKind);
});
onBeforeUnmount(() => props.editor.off("transaction", readKind));

const options = computed(() => [
	{
		label: __("Bulleted list"),
		icon: LucideList,
		onClick: () => runInEditor(props.editor, BulletList.action),
	},
	{
		label: __("Numbered list"),
		icon: LucideListOrdered,
		onClick: () => runInEditor(props.editor, OrderedList.action),
	},
]);
</script>
