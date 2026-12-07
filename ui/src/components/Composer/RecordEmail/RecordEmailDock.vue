<!-- A record page's place for its email writer, such as under the feed: the open writer docks here, and its pill when minimized. -->
<template>
	<div ref="dock" class="flex min-h-0 flex-col" data-email-dock />
</template>

<script setup lang="ts">
import { useTemplateRef, watch } from "vue";
import { addEmailDock, removeEmailDock } from "./emailStore";

const props = defineProps<{ doctype: string; name: string }>();

const dock = useTemplateRef<HTMLElement>("dock");

watch(
	() => [props.doctype, props.name, dock.value] as const,
	([doctype, name, element], _, onCleanup) => {
		if (!element) return;
		addEmailDock(doctype, name, element);
		onCleanup(() => removeEmailDock(doctype, name, element));
	},
	{ immediate: true, flush: "sync" }
);
</script>
