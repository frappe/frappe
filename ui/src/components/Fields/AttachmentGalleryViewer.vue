<!-- An Attachment Gallery's images, one at a time: a Dialog on a computer, a BottomSheet on a phone.
     ← → and the arrow keys move through them, round from the last to the first as desk's lightbox
     does; Esc closes. A phone has no hover, so Delete is in its sheet when the field is editable. -->
<template>
	<BottomSheet v-if="isPhone" v-model:open="open" :title="current?.file_name">
		<div v-if="current" class="flex flex-col gap-3 px-4 pb-8" data-gallery-viewer>
			<img
				:src="current.url"
				:alt="current.file_name"
				class="max-h-[60vh] w-full rounded-4 object-contain"
			/>
			<div class="flex items-center gap-2">
				<Button
					size="lg"
					variant="ghost"
					icon="lucide-arrow-left"
					:label="__('Previous image')"
					:disabled="!canMove"
					@click="move(-1)"
				/>
				<span class="flex-1 text-center text-base text-ink-gray-5">{{ position }}</span>
				<Button
					size="lg"
					variant="ghost"
					icon="lucide-arrow-right"
					:label="__('Next image')"
					:disabled="!canMove"
					@click="move(1)"
				/>
			</div>
			<Button
				v-if="editable"
				size="lg"
				theme="red"
				variant="subtle"
				icon-left="lucide-trash-2"
				:label="__('Delete')"
				data-slot="delete"
				@click="emit('remove', current)"
			/>
		</div>
	</BottomSheet>
	<Dialog v-else v-model:open="open" size="4xl">
		<template #title>
			<div v-if="current" class="flex min-w-0 items-center gap-2" data-gallery-viewer>
				<span class="truncate text-lg-semibold text-ink-gray-8">{{
					current.file_name
				}}</span>
				<span class="shrink-0 text-base text-ink-gray-5">{{ position }}</span>
				<span class="ms-auto flex shrink-0 gap-1">
					<Button
						variant="ghost"
						icon="lucide-arrow-left"
						:label="__('Previous image')"
						:disabled="!canMove"
						@click="move(-1)"
					/>
					<Button
						variant="ghost"
						icon="lucide-arrow-right"
						:label="__('Next image')"
						:disabled="!canMove"
						@click="move(1)"
					/>
				</span>
			</div>
		</template>
		<img
			v-if="current"
			:src="current.url"
			:alt="current.file_name"
			class="mx-auto max-h-[70vh] w-full rounded-4 object-contain"
		/>
	</Dialog>
</template>

<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { BottomSheet, Button, Dialog } from "frappe-ui";
import { useEventListener } from "@vueuse/core";
import { usePhone } from "../../composables/usePhone";
import { translate as __ } from "../../utils/translate";
import type { RecordAttachment } from "./useRecordAttachments";

const props = defineProps<{ images: RecordAttachment[]; editable: boolean }>();
const emit = defineEmits<{ remove: [attachment: RecordAttachment] }>();

/** The image shown; `null` closes the viewer. */
const index = defineModel<number | null>("index", { default: null });

const isPhone = usePhone();
// The last image shown, so the viewer keeps it while its close animation runs.
const shown = ref(0);

const open = computed({
	get: () => index.value !== null,
	set: (value) => {
		if (!value) index.value = null;
	},
});
const current = computed(() => props.images[shown.value]);
const canMove = computed(() => props.images.length > 1);
const position = computed(() => __("{0} of {1}", [shown.value + 1, props.images.length]));

// Immediate: the viewer loads on its first open, with the clicked image's index already set.
watch(
	index,
	(value) => {
		if (value !== null) shown.value = value;
	},
	{ immediate: true }
);

// A deleted image: show its neighbour, or close when none is left.
watch(
	() => props.images.length,
	(length) => {
		if (index.value === null) return;
		index.value = length ? Math.min(index.value, length - 1) : null;
	}
);

function move(step: number) {
	if (index.value === null || !canMove.value) return;
	const length = props.images.length;
	index.value = (index.value + step + length) % length;
}

useEventListener(document, "keydown", (event: KeyboardEvent) => {
	if (index.value === null) return;
	if (event.key === "ArrowLeft") move(-1);
	else if (event.key === "ArrowRight") move(1);
	else return;
	event.preventDefault();
});
</script>
