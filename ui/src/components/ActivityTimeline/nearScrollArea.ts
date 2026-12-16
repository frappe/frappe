import { onBeforeUnmount, ref, watch, type Ref } from "vue";

// how far past the visible part of the scroll area a row starts loading: about a screen ahead
export const NEAR_MARGIN = "1000px 0px";

/**
 * True once `target` comes within NEAR_MARGIN of the visible part of its scroll area, and
 * from then on. True at once where IntersectionObserver is missing.
 */
export function useNearScrollArea(target: Ref<HTMLElement | null>): Ref<boolean> {
	const isNear = ref(typeof IntersectionObserver === "undefined");
	let observer: IntersectionObserver | null = null;
	const stop = () => {
		observer?.disconnect();
		observer = null;
	};

	watch(
		target,
		(el) => {
			stop();
			if (!el || isNear.value) return;
			// the scroll area is the root: a margin on the page would not reach inside it
			observer = new IntersectionObserver(
				(entries) => {
					if (!entries.some((entry) => entry.isIntersecting)) return;
					isNear.value = true;
					stop();
				},
				{ root: getScrollContainer(el), rootMargin: NEAR_MARGIN }
			);
			observer.observe(el);
		},
		{ immediate: true, flush: "post" }
	);
	onBeforeUnmount(stop);
	return isNear;
}

/** The nearest ancestor that scrolls vertically; null means the page. */
export function getScrollContainer(el: HTMLElement): HTMLElement | null {
	for (let node = el.parentElement; node; node = node.parentElement) {
		const { overflowY } = getComputedStyle(node);
		if (overflowY === "auto" || overflowY === "scroll" || overflowY === "overlay") return node;
	}
	return null;
}
