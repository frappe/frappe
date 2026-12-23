<!-- The Signature field's pad: a Dialog on a computer, a BottomSheet on a phone. It opens with the
     stored signature drawn, so new strokes add to it, and emits nothing until Save. -->
<template>
	<component :is="isPhone ? BottomSheet : Dialog" v-model:open="open" :title="title">
		<div :class="isPhone ? 'flex flex-col gap-4 px-4 pb-6' : null">
			<!-- The canvas takes every pointer, so a finger draws instead of scrolling or dragging the sheet. -->
			<div
				ref="pad"
				data-no-sheet-drag
				class="relative w-full overflow-hidden rounded-4 bg-surface-gray-2"
				:class="isPhone ? 'h-43' : 'h-45'"
			>
				<span
					v-if="!hasInk"
					class="pointer-events-none absolute inset-x-0 top-1/2 -translate-y-1/2 text-center text-p-base text-ink-gray-4"
				>
					{{ __("Sign here") }}
				</span>
				<div
					class="pointer-events-none absolute inset-x-6 bottom-9 border-b border-dashed border-outline-gray-3"
					aria-hidden="true"
				/>
				<canvas
					ref="canvas"
					data-signature-canvas
					class="absolute inset-0 size-full cursor-crosshair touch-none dark:invert"
					:aria-label="__('Signature pad')"
					@pointerdown="onPointerDown"
					@pointermove="onPointerMove"
					@pointerup="onPointerUp"
					@pointercancel="onPointerUp"
				/>
			</div>
			<div v-if="isPhone" class="flex gap-2">
				<Button size="lg" variant="ghost" :label="__('Clear')" @click="clear" />
				<Button
					class="flex-1"
					size="lg"
					variant="solid"
					:label="__('Save')"
					@click="save"
				/>
			</div>
		</div>
		<template v-if="!isPhone" #actions>
			<div class="flex items-center justify-between gap-2">
				<Button
					variant="ghost"
					iconLeft="lucide-rotate-ccw"
					:label="__('Clear')"
					@click="clear"
				/>
				<div class="flex gap-2">
					<Button
						:label="__('Cancel', [], 'Secondary button in warning dialog')"
						@click="open = false"
					/>
					<Button variant="solid" :label="__('Save')" @click="save" />
				</div>
			</div>
		</template>
	</component>
</template>

<script setup lang="ts">
import { onBeforeUnmount, ref, watch } from "vue";
import { BottomSheet, Button, Dialog } from "frappe-ui";
import { usePhone } from "../../composables/usePhone";
import { translate as __ } from "../../utils/translate";
import { SignatureSurface, savedSignature } from "./signature";

const props = defineProps<{
	title: string;
	/** The stored signature the pad opens with. */
	value: string | null;
}>();

const emit = defineEmits<{ save: [value: string | null] }>();

const open = defineModel<boolean>("open", { default: false });

const isPhone = usePhone();
const pad = ref<HTMLElement | null>(null);
const canvas = ref<HTMLCanvasElement | null>(null);
const hasInk = ref(false);

let surface: SignatureSurface | null = null;
let observer: ResizeObserver | null = null;
let activePointer: number | null = null;

// The shell mounts the canvas afresh on every open: each open starts from the stored value.
watch(
	canvas,
	(element) => {
		observer?.disconnect();
		surface = element ? new SignatureSurface(element, (ink) => (hasInk.value = ink)) : null;
		if (!surface) return;
		surface.resize();
		hasInk.value = false;
		if (props.value) surface.load(props.value);
		if (typeof ResizeObserver === "undefined" || !pad.value) return;
		observer = new ResizeObserver(() => surface?.resize());
		observer.observe(pad.value);
	},
	{ flush: "post" }
);

onBeforeUnmount(() => observer?.disconnect());

function onPointerDown(event: PointerEvent) {
	if (!surface || event.button > 0) return;
	event.preventDefault();
	canvas.value?.setPointerCapture?.(event.pointerId);
	activePointer = event.pointerId;
	surface.begin(event);
}

function onPointerMove(event: PointerEvent) {
	if (event.pointerId !== activePointer) return;
	const coalesced = event.getCoalescedEvents?.() ?? [];
	for (const each of coalesced.length ? coalesced : [event]) surface?.extend(each);
}

function onPointerUp(event: PointerEvent) {
	if (event.pointerId !== activePointer) return;
	activePointer = null;
	surface?.end();
}

function clear() {
	surface?.clear();
}

function save() {
	const current = surface;
	emit(
		"save",
		savedSignature(current, props.value, () => current!.toDataURL())
	);
	open.value = false;
}
</script>
