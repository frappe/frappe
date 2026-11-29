<template>
	<Dropdown :options="options">
		<Button
			variant="ghost"
			size="xs"
			:label="__('List')"
			:tooltip="__('List')"
			class="aria-pressed:bg-surface-gray-3"
			:aria-pressed="active !== undefined"
		>
			<template #icon>
				<span :class="[(active ?? BulletList).icon, 'size-3.5']" />
			</template>
		</Button>
	</Dropdown>
</template>

<script setup lang="ts">
import { onBeforeUnmount, onMounted, shallowRef } from "vue";
import { Button, Dropdown } from "frappe-ui";
import {
	BulletList,
	OrderedList,
	type CommandMenuItem,
	type TiptapEditor,
} from "frappe-ui/editor";
import { translate as __ } from "../../../utils/translate";
import { runInEditor } from "./runInEditor";

/** Bulleted and numbered lists behind one button whose icon follows the active list. */
const props = defineProps<{ editor: TiptapEditor }>();

const active = shallowRef<CommandMenuItem>();

function readActive() {
	active.value = [OrderedList, BulletList].find((item) => item.isActive?.(props.editor));
}

onMounted(() => {
	readActive();
	props.editor.on("transaction", readActive);
});
onBeforeUnmount(() => props.editor.off("transaction", readActive));

const options = [
	{ item: BulletList, label: __("Bulleted list") },
	{ item: OrderedList, label: __("Numbered list") },
].map(({ item, label }) => ({
	label,
	icon: item.icon,
	onClick: () => runInEditor(props.editor, item.action),
}));
</script>
