<!-- What a header drag draws over the page: the column's label beside the pointer (on its left
     near the window's right edge), and a 2px line in the column gap where it would land. Columns
     do not slide until the drop. -->
<template>
	<Teleport to="body">
		<template v-if="drag">
			<div
				class="pointer-events-none fixed z-50 max-w-48 truncate rounded bg-surface-elevation-2 px-2 py-1 text-sm-medium text-ink-gray-8 shadow-md"
				:style="labelStyle(drag)"
				data-drag-label
			>
				{{ drag.label }}
			</div>
			<div
				v-if="drag.line"
				class="pointer-events-none fixed z-50 border-l-2 border-outline-gray-5"
				:style="{
					left: `${drag.line.left}px`,
					top: `${drag.line.top}px`,
					height: `${drag.line.height}px`,
				}"
				data-drop-line
			/>
		</template>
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
