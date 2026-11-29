<template>
	<Dropdown :options="options">
		<Button variant="ghost" size="xs" :label="__(label)" :tooltip="__(label)">
			<template #icon>
				<span v-if="typeof icon === 'string'" :class="[icon, 'size-3.5']" />
				<component :is="icon" v-else class="size-3.5" />
			</template>
		</Button>
	</Dropdown>
</template>

<script setup lang="ts">
import { computed, type Component } from "vue";
import { Button, Dropdown } from "frappe-ui";
import type { CommandMenuItem, MenuGroupItem, TiptapEditor } from "frappe-ui/editor";
import { translate as __ } from "../../../utils/translate";
import { runInEditor } from "./runInEditor";

/** A toolbar button that opens its commands in a menu; a group becomes a submenu. */
const props = defineProps<{
	editor: TiptapEditor;
	label: string;
	icon: Component | string;
	items: (CommandMenuItem | MenuGroupItem)[];
}>();

function option(item: CommandMenuItem) {
	return {
		label: __(item.label),
		icon: item.icon,
		onClick: () => runInEditor(props.editor, item.action),
	};
}

const options = computed(() =>
	props.items.map((item) =>
		"type" in item && item.type === "group"
			? { label: __(item.label), icon: item.icon, submenu: item.items.map(option) }
			: option(item as CommandMenuItem)
	)
);
</script>
