<!-- One side panel section: a sticky header (title, then its chevron) over rows 10px apart.
     Without a label it draws only its rows. -->
<template>
	<section class="side-panel-section flex flex-col">
		<div
			v-if="label"
			class="sticky top-0 z-[1] flex h-[42px] shrink-0 cursor-pointer select-none items-center gap-1.5 bg-surface-base px-4"
			data-slot="header"
			@click="toggle"
		>
			<button
				type="button"
				class="-mx-1.5 flex min-w-0 items-center gap-1 rounded-4 px-1.5 py-1 text-base font-semibold text-ink-gray-8 focus-visible:bg-surface-gray-2 focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-inset focus-visible:ring-outline-gray-3"
				:aria-expanded="open"
				@click.stop="toggle"
			>
				<span class="truncate">{{ label }}</span>
				<span
					class="size-4 shrink-0 text-ink-gray-5"
					:class="open ? 'lucide-chevron-up' : 'lucide-chevron-down'"
					aria-hidden="true"
				/>
			</button>
			<div
				v-if="$slots.actions"
				class="ml-auto flex cursor-default items-center gap-1"
				@click.stop
			>
				<slot name="actions" />
			</div>
		</div>
		<div
			v-show="!label || open"
			class="flex flex-col gap-2.5 px-4 empty:hidden"
			:class="label ? 'pb-3 pt-1' : 'py-3'"
			data-slot="body"
		>
			<slot />
		</div>
	</section>
</template>

<script setup lang="ts">
defineProps<{
	/** The header's title; without one the section draws no header and cannot close. */
	label?: string;
}>();

const open = defineModel<boolean>("open", { default: true });

function toggle() {
	open.value = !open.value;
}
</script>

<style scoped>
/* The divider sits on the header, so it stays in view while the header is pinned. */
.side-panel-section + .side-panel-section > [data-slot="header"],
.side-panel-section + .side-panel-section > [data-slot="body"]:first-child {
	border-top: 1px solid var(--outline-gray-1);
}
</style>
