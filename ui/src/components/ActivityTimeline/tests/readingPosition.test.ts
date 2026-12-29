// An email row that changes height keeps the rows the user reads in place.
import { afterEach, describe, expect, it, vi } from "vitest";
import { createApp, h, nextTick, ref } from "vue";
import { keepRowsAbove, useKeepReadingPosition } from "../readingPosition";

afterEach(() => {
  document.body.innerHTML = "";
  vi.unstubAllGlobals();
});

function makeFeed({ scrollTop = -500, rowBottom = 300, direction = "column-reverse" } = {}) {
  const feed = document.createElement("div");
  feed.style.overflowY = "auto";
  feed.style.display = "flex";
  feed.style.flexDirection = direction;
  let top = scrollTop;
  Object.defineProperty(feed, "scrollTop", { get: () => top, set: (value) => (top = value) });
  feed.getBoundingClientRect = () => ({ top: 100, bottom: 700 }) as DOMRect;
  const row = document.createElement("div");
  row.getBoundingClientRect = () => ({ top: rowBottom - 40, bottom: rowBottom }) as DOMRect;
  feed.appendChild(row);
  document.body.appendChild(feed);
  return { feed, row };
}

describe("keepRowsAbove", () => {
  it("scrolls by the change of a row in or below the view while older rows are read", () => {
    const { feed, row } = makeFeed();
    keepRowsAbove(row, 60);
    expect(feed.scrollTop).toBe(-560);
    keepRowsAbove(row, -6);
    expect(feed.scrollTop).toBe(-554);
  });

  it("stays at the newest row", () => {
    const { feed, row } = makeFeed({ scrollTop: 0 });
    keepRowsAbove(row, 60);
    expect(feed.scrollTop).toBe(0);
  });

  it("leaves the view alone for a row wholly above it", () => {
    const { feed, row } = makeFeed({ rowBottom: 80 });
    keepRowsAbove(row, 60);
    expect(feed.scrollTop).toBe(-500);
  });

  it("leaves a top-down feed to the browser's scroll anchoring", () => {
    const { feed, row } = makeFeed({ direction: "column" });
    keepRowsAbove(row, 60);
    expect(feed.scrollTop).toBe(-500);
  });
});

describe("useKeepReadingPosition", () => {
  it("scrolls by a watched row's height change", async () => {
    let report: () => void = () => {};
    vi.stubGlobal(
      "ResizeObserver",
      class {
        constructor(callback: ResizeObserverCallback) {
          report = () => callback([{ target: row } as unknown as ResizeObserverEntry], this as never);
        }
        observe() {}
        unobserve() {}
      }
    );
    const { feed, row } = makeFeed();
    let height = 40;
    Object.defineProperty(row, "offsetHeight", { get: () => height });
    const app = createApp({
      setup() {
        useKeepReadingPosition(ref(row));
        return () => h("div");
      },
    });
    app.mount(document.createElement("div"));
    await nextTick();

    height = 220;
    report();
    expect(feed.scrollTop).toBe(-680);
    app.unmount();
  });
});
