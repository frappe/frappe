<!-- Rendered in a picker's footer slot, so it mounts inside the portaled list: frappe-ui gives a list no class
     or size prop. It caps the list at its bound and at the room on the side it opens, and titles an option the list
     truncates. -->
<template>
	<span ref="marker" class="hidden" aria-hidden="true" />
</template>

<script setup lang="ts">
import { inject, onBeforeUnmount, onMounted, ref } from "vue";
import { fieldBoxKey } from "./fieldBox";

// Select keeps this far from the viewport edge when it shifts a wide list left.
const EDGE_GAP = 10;
// The list sits 4px from the row (frappe-ui's offset); the popper flips a list that comes within 10px of
// the window's edge, so a list capped to this gap stays on its side.
const EDGE_ROOM_GAP = 16;
// A list needs about this much room under its row to be usable; with less, it opens above if there is more room there.
const MIN_LIST = 120;

const marker = ref<HTMLElement | null>(null);
const box = inject(fieldBoxKey, ref(null));
let list: HTMLElement | null = null;
let scroller: HTMLElement | null = null;
let ownMaxHeight: string | null = null;

function titleTruncated(event: MouseEvent) {
	const option = (event.target as Element).closest<HTMLElement>('[role="option"]');
	if (!option) return;
	const cut = [...option.querySelectorAll<HTMLElement>(".truncate")].some(
		(label) => label.scrollWidth > label.clientWidth
	);
	option.title = cut ? option.textContent!.trim().replace(/\s+/g, " ") : "";
}

// The list opens below its row, or above it when the room below is too short and the room above is larger.
// Capping it to the room on that side keeps it in the window: too tall to fit below, the popper flips it above.
function fit() {
	const row = box.value?.getBoundingClientRect();
	const scroller = findScroller();
	if (!row || !scroller) return;
	if (ownMaxHeight === null) ownMaxHeight = getComputedStyle(scroller).maxHeight;
	const below = innerHeight - row.bottom - EDGE_ROOM_GAP;
	const above = row.top - EDGE_ROOM_GAP;
	const room = `${Math.max(below >= MIN_LIST ? below : Math.max(below, above), 0)}px`;
	scroller.style.maxHeight =
		!ownMaxHeight || ownMaxHeight === "none" ? room : `min(${ownMaxHeight}, ${room})`;
}

// Chrome makes a list that overflows a Tab stop. A Tab from the last row would land in it, not leave the row.
function leaveTabOrder() {
	findScroller()?.setAttribute("tabindex", "-1");
}

function findScroller() {
	scroller ??= list?.querySelector<HTMLElement>('[role="presentation"]') ?? null;
	return scroller;
}

onMounted(() => {
	list = marker.value?.closest<HTMLElement>('[data-slot="content"]') ?? null;
	fit();
	leaveTabOrder();
	addEventListener("resize", fit);
	addEventListener("scroll", fit, true);
	const bound = box.value?.closest<HTMLElement>("[data-picker-bound]")?.getBoundingClientRect();
	if (bound?.width) {
		// The viewport edge shifts a wide list left, so the cap also keeps its left edge on the bound's.
		const room = Math.min(bound.width, innerWidth - bound.left - EDGE_GAP);
		list?.style.setProperty("max-width", `${room}px`);
	}
	list?.addEventListener("mouseover", titleTruncated);
});

onBeforeUnmount(() => {
	list?.removeEventListener("mouseover", titleTruncated);
	removeEventListener("resize", fit);
	removeEventListener("scroll", fit, true);
});
</script>
