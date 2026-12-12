<!-- A record page's place for its email writer, such as under the feed: the open writer docks here, and its pill when minimized. The `pill-actions` slot adds the page's own buttons to that pill. -->
<template>
	<div ref="dock" class="flex min-h-0 flex-col" data-email-dock />
</template>

<script setup lang="ts">
import { useTemplateRef, watch } from "vue";
import { addEmailDock, removeEmailDock } from "./emailStore";

const props = defineProps<{ doctype: string; name: string }>();

const slots = defineSlots<{
	/**
	 * Buttons the docked writer's minimized pill shows before its Close, such as a page's Add a
	 * comment. Use ghost `sm` Buttons with an icon, as the pill's own are. A floating writer and
	 * a phone leave them out.
	 */
	"pill-actions"?: () => any;
}>();

const dock = useTemplateRef<HTMLElement>("dock");

watch(
	() => [props.doctype, props.name, dock.value] as const,
	([doctype, name, element], _, onCleanup) => {
		if (!element) return;
		addEmailDock(doctype, name, { element, pillActions: () => slots["pill-actions"]?.() });
		onCleanup(() => removeEmailDock(doctype, name, element));
	},
	{ immediate: true, flush: "sync" }
);
</script>
