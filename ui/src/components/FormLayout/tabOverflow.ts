/** Which ends of a horizontal scroll box hold content out of view. */
export function hiddenEnds({
	scrollLeft,
	clientWidth,
	scrollWidth,
}: Pick<HTMLElement, "scrollLeft" | "clientWidth" | "scrollWidth">) {
	return {
		start: scrollLeft > 1,
		end: scrollLeft + clientWidth < scrollWidth - 1,
	};
}

/** Where the chevron scrolls to: most of a view further on, else back to the start. */
export function nextScrollLeft(
	box: Pick<HTMLElement, "scrollLeft" | "clientWidth" | "scrollWidth">
) {
	return hiddenEnds(box).end ? box.scrollLeft + box.clientWidth * 0.8 : 0;
}

/** Room kept at the ends for the fade and the chevron pinned there. */
const EDGE = 64;

/** The strip's scroll that brings `tab` into view, moving it as little as it can. */
export function scrollLeftToShow(
	box: Pick<HTMLElement, "scrollLeft" | "clientWidth">,
	tab: Pick<HTMLElement, "offsetLeft" | "offsetWidth">
) {
	const end = tab.offsetLeft + tab.offsetWidth;
	if (tab.offsetLeft < box.scrollLeft + EDGE) return Math.max(0, tab.offsetLeft - EDGE);
	if (end > box.scrollLeft + box.clientWidth - EDGE) return end - box.clientWidth + EDGE;
	return box.scrollLeft;
}
