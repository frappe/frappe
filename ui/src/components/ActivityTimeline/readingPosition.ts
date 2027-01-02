import { onBeforeUnmount, watch, type Ref } from "vue";
import { getScrollContainer } from "./nearScrollArea";

// one observer for every email row; the last height seen per row
const heights = new WeakMap<Element, number>();
let observer: ResizeObserver | null = null;

/**
 * Keep the rows the user reads in place while `target` changes height, as an email's iframe
 * builds and measures itself. The timeline is column-reverse, pinned to its newest row, with
 * scroll anchoring off, so a row that grows or shrinks moves every row above it.
 */
export function useKeepReadingPosition(target: Ref<HTMLElement | null>): void {
	if (typeof ResizeObserver === "undefined") return;
	watch(
		target,
		(el, previous) => {
			if (previous) getObserver().unobserve(previous);
			if (!el) return;
			heights.set(el, el.offsetHeight);
			getObserver().observe(el);
		},
		{ immediate: true, flush: "post" }
	);
	onBeforeUnmount(() => target.value && observer?.unobserve(target.value));
}

function getObserver(): ResizeObserver {
	observer ??= new ResizeObserver((entries) => {
		for (const { target } of entries) {
			const height = (target as HTMLElement).offsetHeight;
			const change = height - (heights.get(target) ?? height);
			heights.set(target, height);
			if (change) keepRowsAbove(target as HTMLElement, change);
		}
	});
	return observer;
}

/** Scroll by the row's change when it moved rows in view, unless the feed shows its newest row. */
export function keepRowsAbove(row: HTMLElement, change: number): void {
	const scroller = getScrollContainer(row);
	if (!scroller || getComputedStyle(scroller).flexDirection !== "column-reverse") return;
	// at the newest row (scrollTop 0): stay there, as new content should push older rows up
	if (Math.abs(scroller.scrollTop) < 1) return;
	// a row wholly above the view moves only rows above it, out of view
	if (row.getBoundingClientRect().bottom <= scroller.getBoundingClientRect().top) return;
	scroller.scrollTop -= change;
}
