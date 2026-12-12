<!-- The docked writer's top edge: drag it, or press the up and down arrows, to change the body's height. -->
<template>
	<button
		type="button"
		class="absolute left-1/2 top-0 z-10 flex h-3 w-24 -translate-x-1/2 cursor-ns-resize touch-none items-center justify-center opacity-0 transition-opacity hover:opacity-100 focus-visible:opacity-100 focus-visible:outline-none group-hover/composer:opacity-60 [@media(hover:none)]:opacity-60"
		:class="{ '!opacity-100': dragStart }"
		:aria-label="__('Resize editor')"
		data-email-resize
		@pointerdown="start"
		@pointermove="move"
		@pointerup="dragStart = null"
		@pointercancel="dragStart = null"
		@keydown="onKey"
	>
		<span class="h-1 w-10 rounded-full bg-surface-gray-4" />
	</button>
</template>

<script setup lang="ts">
import { ref } from "vue";
import { translate as __ } from "../../../utils/translate";

const props = defineProps<{
	/** The body's height the user set, 0 while it follows its content. */
	height: number;
}>();
const emit = defineEmits<{ resize: [pixels: number] }>();

const KEY_STEP = 16;
const dragStart = ref<{ y: number; height: number } | null>(null);

function start(event: PointerEvent) {
	event.preventDefault();
	const grip = event.currentTarget as HTMLElement;
	// Best effort: a synthetic event has no pointer to capture.
	try {
		grip.setPointerCapture(event.pointerId);
	} catch {}
	dragStart.value = { y: event.clientY, height: bodyHeight(grip) };
}

// Up makes the body taller, as the edge follows the pointer.
function move(event: PointerEvent) {
	if (!dragStart.value) return;
	emit("resize", dragStart.value.height + dragStart.value.y - event.clientY);
}

function onKey(event: KeyboardEvent) {
	const step = { ArrowUp: KEY_STEP, ArrowDown: -KEY_STEP }[event.key];
	if (!step) return;
	event.preventDefault();
	emit("resize", (props.height || bodyHeight(event.currentTarget as HTMLElement)) + step);
}

function bodyHeight(grip: HTMLElement) {
	const body = grip
		.closest("[data-email-window]")
		?.querySelector<HTMLElement>("[data-email-body]");
	return body?.offsetHeight ?? 0;
}
</script>
