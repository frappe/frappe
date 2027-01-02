import { describe, expect, it } from "vitest";
import { hiddenEnds, nextScrollLeft, scrollLeftToShow } from "../tabOverflow";

// A strip 400px wide over 1000px of tabs.
const strip = (scrollLeft: number) => ({ scrollLeft, clientWidth: 400, scrollWidth: 1000 });

describe("tab strip overflow", () => {
	it("knows which ends hold tabs out of view", () => {
		expect(hiddenEnds(strip(0))).toEqual({ start: false, end: true });
		expect(hiddenEnds(strip(300))).toEqual({ start: true, end: true });
		expect(hiddenEnds(strip(600))).toEqual({ start: true, end: false });
		expect(hiddenEnds({ scrollLeft: 0, clientWidth: 400, scrollWidth: 400 })).toEqual({
			start: false,
			end: false,
		});
	});

	it("moves the chevron most of a view on, then back to the start", () => {
		expect(nextScrollLeft(strip(0))).toBe(320);
		expect(nextScrollLeft(strip(600))).toBe(0);
	});

	it("brings the open tab into view clear of the chevron", () => {
		// already in view: the strip stays put
		expect(scrollLeftToShow(strip(0), { offsetLeft: 100, offsetWidth: 80 })).toBe(0);
		// past the end: its end lands 64px short of the strip's edge
		expect(scrollLeftToShow(strip(0), { offsetLeft: 700, offsetWidth: 80 })).toBe(444);
		// before the start
		expect(scrollLeftToShow(strip(600), { offsetLeft: 200, offsetWidth: 80 })).toBe(136);
		expect(scrollLeftToShow(strip(600), { offsetLeft: 20, offsetWidth: 80 })).toBe(0);
	});
});
