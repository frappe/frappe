<template>
	<span
		class="inline-flex max-w-full items-center gap-0.5 border border-outline-gray-1 bg-surface-base ps-1.5 text-sm text-ink-gray-7 transition-colors"
		:class="[
			panel ? 'h-5 rounded-1' : 'h-7 rounded-4 max-sm:gap-0 max-sm:ps-2.5',
			crossSpace,
			removable ? 'hover:border-outline-gray-2 hover:bg-surface-gray-1' : '',
		]"
	>
		<span class="truncate" :title="label">{{ label }}</span>
		<!-- A row at rest keeps the × as space, so opening it never rewraps the chips. -->
		<span
			v-if="removable !== undefined"
			role="button"
			tabindex="-1"
			:aria-hidden="!removable"
			class="inline-flex size-4 shrink-0 items-center justify-center opacity-70 hover:opacity-100"
			:class="[
				removable ? 'cursor-pointer' : 'invisible',
				panel ? '' : 'max-sm:h-full max-sm:w-7',
			]"
			@click="onClick"
			@pointerdown="removable && $event.stopPropagation()"
		>
			<span class="lucide-x size-3" :class="panel ? '' : 'max-sm:size-3.5'" />
		</span>
	</span>
</template>

<script setup lang="ts">
import { computed } from "vue";

const props = withDefaults(
	defineProps<{
		label: string;
		/** The 20px chip of a panel row; else the 28px one of the form, whose × is wider on a phone. */
		panel?: boolean;
		/** Draws the ×: live when true, held as empty space when false, absent when omitted. */
		removable?: boolean;
	}>(),
	{ removable: undefined }
);
const emit = defineEmits<{ remove: [] }>();

// The × glyph is smaller than its box: the end padding makes up the difference, so the space
// after the glyph matches the space before the text.
const crossSpace = computed(() => {
	if (props.removable === undefined) return props.panel ? "pe-1.5" : "pe-1.5 max-sm:pe-2.5";
	return props.panel ? "pe-0.5" : "pe-0.5 max-sm:pe-0";
});

// A held × is not a button: its click goes on to the row, which opens.
function onClick(event: MouseEvent) {
	if (!props.removable) return;
	event.stopPropagation();
	emit("remove");
}
</script>
