<template>
	<Popover v-model:open="open" :side="side" align="start">
		<template #trigger>
			<slot />
		</template>
		<!-- Capped to the space reka measures, so all colours stay reachable on a phone -->
		<div
			class="flex max-h-[calc(var(--reka-popover-content-available-height)-0.5rem)] w-52 flex-col"
		>
			<p
				class="flex shrink-0 items-center gap-2 border-b border-outline-gray-2 px-3 py-2 text-base text-ink-gray-8"
			>
				<span
					class="size-2.5 shrink-0 rounded-full"
					:class="TAG_COLORS[TAG_COLOR_NAMES[colorIndex]]"
				/>
				<span class="min-w-0 truncate">{{ tag }}</span>
			</p>
			<div class="flex min-h-0 flex-col overflow-y-auto p-1">
				<!-- frappe-ui has no single-choice colour list; tabindex -1 keeps the
				     popover's autofocus off the first row -->
				<button
					v-for="(name, index) in TAG_COLOR_NAMES"
					:key="name"
					tabindex="-1"
					class="flex h-8 shrink-0 items-center gap-2 rounded-4 px-2 text-base text-ink-gray-7"
					:class="{ 'bg-surface-alpha-gray-2': index === colorIndex }"
					@mouseenter="colorIndex = index"
					@click="emit('select', name)"
				>
					<span class="size-2.5 shrink-0 rounded-full" :class="TAG_COLORS[name]" />
					{{ __(name) }}
				</button>
			</div>
		</div>
	</Popover>
</template>

<script setup lang="ts">
import { useEventListener } from "@vueuse/core";
import { Popover } from "frappe-ui";
import { ref, watch } from "vue";
import { translate as __ } from "../../utils/translate";
import { TAG_COLOR_NAMES, TAG_COLORS } from "./colors";

defineProps<{ tag: string; side: "left" | "bottom" }>();
const emit = defineEmits<{ select: [color: string] }>();
const open = defineModel<boolean>("open", { required: true });

const colorIndex = ref(0);

function handleKeydown(event: KeyboardEvent) {
	const count = TAG_COLOR_NAMES.length;
	if (event.key === "ArrowDown" || event.key === "ArrowUp") {
		event.preventDefault();
		const step = event.key === "ArrowDown" ? 1 : -1;
		colorIndex.value = (colorIndex.value + step + count) % count;
	} else if (event.key === "Enter") {
		event.preventDefault();
		emit("select", TAG_COLOR_NAMES[colorIndex.value]);
	}
}

// Capture phase: no input takes the keys here, so a host's single-key shortcuts
// would fire and close the popover. Escape and Tab stay with reka.
useEventListener(
	document,
	"keydown",
	(event: KeyboardEvent) => {
		if (!open.value) return;
		handleKeydown(event);
		if (event.key !== "Escape" && event.key !== "Tab") event.stopPropagation();
	},
	{ capture: true }
);

watch(open, () => (colorIndex.value = 0));
</script>
