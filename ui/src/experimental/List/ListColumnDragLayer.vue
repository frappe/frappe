<!-- What a header drag draws over the page: the column's label beside the pointer, on its left
     near the window's right edge. The columns themselves slide (useColumnDrag's columnStyle). -->
<template>
	<Teleport to="body">
		<div
			v-if="drag"
			class="pointer-events-none fixed z-50 max-w-48 truncate rounded bg-surface-elevation-2 px-2 py-1 text-sm-medium text-ink-gray-8 shadow-md"
			:style="labelStyle(drag)"
			data-drag-label
		>
			{{ drag.label }}
		</div>
	</Teleport>
</template>

<script setup lang="ts">
import type { ColumnDrag } from "./useColumnDrag";

defineProps<{ drag: ColumnDrag | null }>();

const POINTER_OFFSET = 12;
const LABEL_ROOM = 200;

function labelStyle({ x, y }: ColumnDrag) {
	const top = `${y + POINTER_OFFSET}px`;
	if (x + LABEL_ROOM > window.innerWidth) {
		return { top, right: `${window.innerWidth - x + POINTER_OFFSET}px` };
	}
	return { top, left: `${x + POINTER_OFFSET}px` };
}
</script>
