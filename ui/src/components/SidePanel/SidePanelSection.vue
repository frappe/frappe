<!-- One side panel section: a sticky header (title, then its chevron) over rows 10px apart.
     Without a label it draws only its rows. -->
<template>
	<section ref="sectionElement" class="side-panel-section flex flex-col">
		<!-- -1px: the divider tucks under the scroll box's edge instead of doubling the line above. -->
		<div
			v-if="label"
			ref="headerElement"
			:data-stuck="stuck || undefined"
			class="sticky -top-px z-[1] flex h-[42px] shrink-0 cursor-pointer select-none items-center gap-1.5 bg-surface-base px-4"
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
		<!-- Closed rows stay mounted, so a row's own state survives. -->
		<div
			class="section-content"
			data-slot="content"
			:data-state="shown ? 'open' : 'closed'"
			@transitionend.self="sliding = false"
		>
			<div :class="{ sliding }" :inert="!shown || undefined">
				<div
					class="flex flex-col gap-2.5 px-4 empty:hidden"
					:class="label ? 'pb-3 pt-1' : 'py-3'"
					data-slot="body"
				>
					<slot />
				</div>
			</div>
		</div>
	</section>
</template>

<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { useStuckHeader } from "./useStuckHeader";

const props = defineProps<{
	/** The header's title; without one the section draws no header and cannot close. */
	label?: string;
}>();

const open = defineModel<boolean>("open", { default: true });

const shown = computed(() => !props.label || open.value);

// Rows are clipped only while they slide, so a focused field's ring is not cut at rest.
const sliding = ref(false);
// Reduced motion has no transition, so no transitionend would clear it.
watch(shown, () => (sliding.value = !matchMedia("(prefers-reduced-motion: reduce)").matches));

const sectionElement = ref<HTMLElement | null>(null);
const headerElement = ref<HTMLElement | null>(null);
const stuck = useStuckHeader(sectionElement, headerElement);

function toggle() {
	open.value = !open.value;
}
</script>

<style scoped>
/* The divider sits on the header, so it stays in view while the header is pinned. */
.side-panel-section + .side-panel-section > [data-slot="header"],
.side-panel-section
	+ .side-panel-section
	> [data-slot="content"]:first-child:not(:has([data-slot="body"]:empty)) {
	border-top: 1px solid var(--outline-gray-1);
}

/* While rows pass under the pinned header, a soft shadow (the Grid's scroll shadow) shows it floats. */
[data-slot="header"]::after {
	content: "";
	position: absolute;
	inset-inline: 0;
	top: 100%;
	height: 8px;
	pointer-events: none;
	opacity: 0;
	transition: opacity 0.15s ease;
	background: linear-gradient(to bottom, rgb(0 0 0 / 0.06), transparent);
}
[data-slot="header"][data-stuck]::after {
	opacity: 1;
}
/* Black at 6% does not show on a dark surface. */
[data-theme="dark"] [data-slot="header"]::after {
	background: linear-gradient(to bottom, rgb(0 0 0 / 0.4), transparent);
}

/* Plain CSS, as FormLayoutSection's, so it ships whatever the host's Tailwind scans. */
.section-content {
	display: grid;
	grid-template-rows: 1fr;
	transition: grid-template-rows 300ms ease-out;
}
.section-content[data-state="closed"] {
	grid-template-rows: 0fr;
}
.section-content > div {
	min-height: 0;
}
.section-content[data-state="closed"] > div,
.section-content > .sliding {
	overflow: hidden;
}
@media (prefers-reduced-motion: reduce) {
	.section-content {
		transition: none;
	}
}
</style>
