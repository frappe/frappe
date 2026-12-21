<template>
	<span ref="anchor" class="inline-flex">
		<Dropdown :options="options" @update:open="version++">
			<Button variant="ghost" size="xs" :label="__(label)" :tooltip="__(label)">
				<template #icon>
					<span v-if="typeof icon === 'string'" :class="[icon, 'size-3.5']" />
					<component :is="icon" v-else class="size-3.5" />
				</template>
			</Button>
		</Dropdown>
	</span>
</template>

<script setup lang="ts">
import { computed, ref, useTemplateRef, type Component } from "vue";
import { Button, Dropdown } from "frappe-ui";
import type { CommandMenuItem, MenuGroupItem, TiptapEditor } from "frappe-ui/editor";
import { translate as __ } from "../../../utils/translate";
import { runInEditor } from "./runInEditor";

const props = defineProps<{
	editor: TiptapEditor;
	label: string;
	icon: Component | string;
	items: (CommandMenuItem | MenuGroupItem)[];
}>();

const version = ref(0);
const anchor = useTemplateRef<HTMLElement>("anchor");

function isGroup(item: CommandMenuItem | MenuGroupItem): item is MenuGroupItem {
	return "type" in item && item.type === "group";
}

function isAvailable(item: CommandMenuItem) {
	return item.isAvailable?.(props.editor) !== false;
}

function option(item: CommandMenuItem) {
	return {
		label: __(item.getLabel?.(props.editor) ?? item.label),
		icon: item.icon,
		selected: item.isActive?.(props.editor) === true,
		disabled: item.isDisabled?.(props.editor) === true,
		onClick: () => runInEditor(props.editor, item.action, anchor.value ?? undefined),
	};
}

const options = computed(() => {
	void version.value;
	return props.items.flatMap((item) => {
		if (!isGroup(item)) return isAvailable(item) ? [option(item)] : [];
		const submenu = item.items.filter(isAvailable).map(option);
		return submenu.length ? [{ label: __(item.label), icon: item.icon, submenu }] : [];
	});
});
</script>
