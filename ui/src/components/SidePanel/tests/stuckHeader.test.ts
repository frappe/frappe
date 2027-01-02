import { afterEach, describe, expect, it } from "vitest";
import { createApp, h, nextTick } from "vue";
import type { App } from "vue";
import SidePanelSection from "../SidePanelSection.vue";
import { isHeaderOverRows, scrollParentOf } from "../useStuckHeader";

let app: App | undefined;
let scroller: HTMLElement | undefined;

afterEach(() => {
  app?.unmount();
  scroller?.remove();
  app = undefined;
  scroller = undefined;
});

function rect(top: number, bottom: number) {
  return new DOMRect(0, top, 300, bottom - top);
}

function frame() {
  return new Promise((resolve) => requestAnimationFrame(resolve));
}

async function mountInScroller() {
  scroller = document.createElement("div");
  scroller.style.overflowY = "auto";
  document.body.appendChild(scroller);
  app = createApp({
    render: () => h(SidePanelSection, { label: "Details" }, () => h("p", "row")),
  });
  app.mount(scroller);
  await nextTick();
  const section = scroller.querySelector("section")!;
  const header = section.querySelector<HTMLElement>('[data-slot="header"]')!;
  return { section, header };
}

describe("isHeaderOverRows", () => {
  it("is false at rest, with the header at its section's top", () => {
    expect(isHeaderOverRows(rect(0, 200), rect(0, 42))).toBe(false);
  });

  it("is true while the header is pinned and rows pass under it", () => {
    expect(isHeaderOverRows(rect(-80, 120), rect(-1, 41))).toBe(true);
  });

  it("is false once the section's end pushes the header out", () => {
    expect(isHeaderOverRows(rect(-180, 20), rect(-22, 20))).toBe(false);
  });

  it("is false for a closed section, which is only its header", () => {
    expect(isHeaderOverRows(rect(-1, 41), rect(-1, 41))).toBe(false);
  });
});

describe("scrollParentOf", () => {
  it("finds the nearest ancestor that scrolls vertically", () => {
    const outer = document.createElement("div");
    outer.style.overflowY = "scroll";
    const middle = document.createElement("div");
    const child = document.createElement("div");
    outer.appendChild(middle).appendChild(child);
    document.body.appendChild(outer);
    expect(scrollParentOf(child)).toBe(outer);
    outer.remove();
  });

  it("is null when nothing above scrolls", () => {
    const child = document.createElement("div");
    document.body.appendChild(child);
    expect(scrollParentOf(child)).toBeNull();
    child.remove();
  });
});

describe("SidePanelSection shadow", () => {
  it("marks the header stuck only while rows scroll under it", async () => {
    const { section, header } = await mountInScroller();
    await frame();
    expect(header.hasAttribute("data-stuck")).toBe(false);

    section.getBoundingClientRect = () => rect(-80, 120);
    header.getBoundingClientRect = () => rect(-1, 41);
    scroller!.dispatchEvent(new Event("scroll"));
    await frame();
    await nextTick();
    expect(header.hasAttribute("data-stuck")).toBe(true);

    section.getBoundingClientRect = () => rect(0, 200);
    header.getBoundingClientRect = () => rect(0, 42);
    scroller!.dispatchEvent(new Event("scroll"));
    await frame();
    await nextTick();
    expect(header.hasAttribute("data-stuck")).toBe(false);
  });
});
