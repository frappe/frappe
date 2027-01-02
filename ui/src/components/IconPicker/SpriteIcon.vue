<!-- One icon from the page's sprite by its bare name: a Lucide icon or a Custom Icon. The first one drawn fills the sprite. -->
<template>
	<svg
		class="size-4 shrink-0"
		viewBox="0 0 24 24"
		fill="none"
		stroke="currentColor"
		stroke-width="1.5"
		stroke-linecap="round"
		stroke-linejoin="round"
		aria-hidden="true"
	>
		<!-- Keyed by the sprite's version: not every browser draws a symbol that arrives after its <use>. -->
		<use :key="iconSets.version" :href="`#${symbolId(name)}`" />
	</svg>
</template>

<script setup lang="ts">
import { iconSets, loadIcons, symbolId } from "./iconSource";

defineProps<{
	/** A bare icon name, such as `mail`. */
	name: string;
}>();

void loadIcons();
</script>
