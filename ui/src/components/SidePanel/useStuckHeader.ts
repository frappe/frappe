import { onBeforeUnmount, ref, watch, type Ref } from "vue";

/** The nearest ancestor that scrolls vertically, or null when the page itself scrolls. */
export function scrollParentOf(element: HTMLElement): HTMLElement | null {
	for (let parent = element.parentElement; parent; parent = parent.parentElement) {
		const { overflowY } = getComputedStyle(parent);
		if (overflowY === "auto" || overflowY === "scroll" || overflowY === "overlay") return parent;
	}
	return null;
}

/**
 * Whether a sticky header is pinned with its own section's rows passing under it.
 * False at rest, for a closed section, and once the section's end pushes the header out.
 */
export function isHeaderOverRows(section: DOMRect, header: DOMRect): boolean {
	return section.top < header.top - 0.5 && section.bottom > header.bottom + 0.5;
}

export function useStuckHeader(
	sectionElement: Ref<HTMLElement | null>,
	headerElement: Ref<HTMLElement | null>
): Ref<boolean> {
	const stuck = ref(false);
	let frame = 0;

	function update() {
		frame = 0;
		const section = sectionElement.value;
		const header = headerElement.value;
		stuck.value =
			!!section &&
			!!header &&
			isHeaderOverRows(section.getBoundingClientRect(), header.getBoundingClientRect());
	}

	function schedule() {
		if (!frame) frame = requestAnimationFrame(update);
	}

	// A section that opens or closes moves the ones below it without a scroll event.
	const resizeObserver = new ResizeObserver(schedule);
	let scroller: HTMLElement | Window | null = null;

	function detach() {
		scroller?.removeEventListener("scroll", schedule);
		resizeObserver.disconnect();
		scroller = null;
	}

	watch(
		headerElement,
		(header) => {
			detach();
			stuck.value = false;
			if (!header || !sectionElement.value) return;
			scroller = scrollParentOf(sectionElement.value) ?? window;
			scroller.addEventListener("scroll", schedule, { passive: true });
			resizeObserver.observe(sectionElement.value);
			schedule();
		},
		{ flush: "post" }
	);

	onBeforeUnmount(() => {
		detach();
		cancelAnimationFrame(frame);
	});

	return stuck;
}
