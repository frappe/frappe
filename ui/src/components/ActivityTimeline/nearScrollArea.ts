import { onBeforeUnmount, ref, watch, type Ref } from "vue";

// how far past the visible part of the scroll area a row starts loading: about a screen ahead
export const NEAR_MARGIN = "1000px 0px";

// rows that came near mount one per idle moment, nearest to view first, so a fast scroll does
// not build several iframes in one frame; the timeout bounds the wait while the scroll goes on
const IDLE_TIMEOUT = 200;

interface WaitingRow {
	el: HTMLElement;
	root: HTMLElement | null;
	mount: () => void;
}

const waiting = new Set<WaitingRow>();
let isScheduled = false;

/**
 * True once `target` comes within NEAR_MARGIN of the visible part of its scroll area and an
 * idle moment follows, and from then on. True at once where IntersectionObserver is missing.
 */
export function useNearScrollArea(target: Ref<HTMLElement | null>): Ref<boolean> {
	const isNear = ref(typeof IntersectionObserver === "undefined");
	let observer: IntersectionObserver | null = null;
	let row: WaitingRow | null = null;
	const stop = () => {
		observer?.disconnect();
		observer = null;
		if (row) waiting.delete(row);
		row = null;
	};

	watch(
		target,
		(el) => {
			stop();
			if (!el || isNear.value) return;
			// the scroll area is the root: a margin on the page would not reach inside it
			const root = getScrollContainer(el);
			const mount = () => {
				isNear.value = true;
				stop();
			};
			const current: WaitingRow = { el, root, mount };
			row = current;
			// watch until mounted: a row scrolled past before its turn leaves the queue
			const onChange = (entries: IntersectionObserverEntry[]) => {
				if (entries.at(-1)?.isIntersecting) enqueue(current);
				else waiting.delete(current);
			};
			observer = new IntersectionObserver(onChange, { root, rootMargin: NEAR_MARGIN });
			observer.observe(el);
		},
		{ immediate: true, flush: "post" }
	);
	onBeforeUnmount(stop);
	return isNear;
}

/** The nearest ancestor below body that scrolls vertically; null means the page. */
export function getScrollContainer(el: HTMLElement): HTMLElement | null {
	for (let node = el.parentElement; node && node !== document.body; node = node.parentElement) {
		const { overflowY } = getComputedStyle(node);
		if (overflowY === "auto" || overflowY === "scroll" || overflowY === "overlay") return node;
	}
	return null;
}

function enqueue(row: WaitingRow) {
	waiting.add(row);
	if (!isScheduled) scheduleNext();
}

function scheduleNext() {
	isScheduled = true;
	const run = () => {
		isScheduled = false;
		getNearestRow()?.mount();
		if (waiting.size) scheduleNext();
	};
	if (typeof requestIdleCallback === "function") requestIdleCallback(run, { timeout: IDLE_TIMEOUT });
	else setTimeout(run);
}

function getNearestRow(): WaitingRow | null {
	let nearest: WaitingRow | null = null;
	let nearestDistance = Infinity;
	for (const row of waiting) {
		const distance = getDistanceFromView(row);
		if (distance < nearestDistance) [nearest, nearestDistance] = [row, distance];
	}
	return nearest;
}

function getDistanceFromView({ el, root }: WaitingRow): number {
	const rect = el.getBoundingClientRect();
	const view = root?.getBoundingClientRect() ?? { top: 0, bottom: window.innerHeight };
	return Math.max(0, view.top - rect.bottom, rect.top - view.bottom);
}
