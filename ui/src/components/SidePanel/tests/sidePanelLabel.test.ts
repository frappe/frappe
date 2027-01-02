// The side panel shell's label tip and error ring: the tip shows the full label and the field's
// description on hover, on a key's focus in the row and on a tap on a touch screen.
import { afterEach, describe, expect, it, vi } from "vitest";
import { createApp, h, nextTick, ref } from "vue";
import type { App } from "vue";
import SidePanelField from "../SidePanelField.vue";
import { sanitizeHtml } from "../../../utils/sanitize";

// happy-dom breaks DOMPurify (it keeps `onerror`), so this checks the wiring, as `fieldDescription.test` does.
vi.mock("../../../utils/sanitize", () => ({
  sanitizeHtml: vi.fn((html: string) => html.replace(/ onerror="[^"]*"/, "")),
}));

let app: App | undefined;

afterEach(() => {
  app?.unmount();
  app = undefined;
  document.body.innerHTML = "";
  vi.unstubAllGlobals();
  delete (HTMLElement.prototype as any).scrollWidth;
});

function mount(props: Record<string, unknown>) {
  const host = document.createElement("div");
  document.body.appendChild(host);
  app = createApp({
    render: () =>
      h(
        SidePanelField,
        { label: "Qty", ...props },
        { default: () => h("input", { "data-slot": "control" }) },
      ),
  });
  app.mount(host);
  return host;
}

function label(root: HTMLElement) {
  return root.querySelector<HTMLElement>(".grid > div")!;
}

const tip = () => document.querySelector('[data-slot="bubble"]');

async function settle(ms = 0) {
  await new Promise((resolve) => setTimeout(resolve, ms));
  await nextTick();
}

async function hover(target: HTMLElement) {
  target.dispatchEvent(
    new PointerEvent("pointermove", { bubbles: true, pointerType: "mouse" }),
  );
  await settle(600);
}

function touchScreen() {
  vi.stubGlobal("matchMedia", (query: string) => ({
    matches: query === "(pointer: coarse)",
    media: query,
    addEventListener() {},
    removeEventListener() {},
  }));
}

describe("the label tip", () => {
  it("shows the label and the description on hover", async () => {
    const root = mount({ description: "How many units" });
    await hover(label(root));
    expect(tip()!.textContent).toContain("Qty");
    expect(tip()!.textContent).toContain("How many units");
  });

  it("shows no tip for a label that fits and has no description", async () => {
    const root = mount({});
    await hover(label(root));
    expect(tip()).toBeNull();
  });

  it("still shows a cut-off label in full without a description", async () => {
    Object.defineProperty(HTMLElement.prototype, "scrollWidth", {
      configurable: true,
      get: () => 500,
    });
    const text = ref("Qty");
    const host = document.createElement("div");
    document.body.appendChild(host);
    app = createApp({
      render: () => h(SidePanelField, { label: text.value }, () => h("input")),
    });
    app.mount(host);
    text.value = "A label far too long for its column";
    await settle();
    await hover(label(host));
    expect(tip()!.textContent).toBe("A label far too long for its column");
  });

  it("draws the description as sanitised HTML whose links open in a new tab", async () => {
    const root = mount({
      description: 'See <a href="/docs">the docs</a><img src="x" onerror="alert(1)">',
    });
    await hover(label(root));
    expect(sanitizeHtml).toHaveBeenCalledWith(
      expect.stringContaining('target="_blank"'),
      expect.objectContaining({ FORBID_TAGS: ["style", "form"] }),
    );
    expect(tip()!.querySelector("a")!.getAttribute("target")).toBe("_blank");
    expect(tip()!.querySelector("img")!.hasAttribute("onerror")).toBe(false);
  });

  it("shows while a key holds focus in the row, and hides when it leaves", async () => {
    const root = mount({ description: "How many units" });
    root.querySelector("input")!.focus();
    await settle();
    expect(tip()!.textContent).toContain("How many units");

    root.querySelector("input")!.blur();
    await settle(50);
    expect(tip()).toBeNull();
  });

  it("shows no tip on a key's focus without a description", async () => {
    const root = mount({});
    root.querySelector("input")!.focus();
    await settle();
    expect(document.querySelector('[data-slot="content"]')).toBeNull();
  });

  it("shows on a key's focus after a cancelled press, such as a scroll", async () => {
    const root = mount({ description: "How many units" });
    const input = root.querySelector("input")!;
    input.dispatchEvent(new PointerEvent("pointerdown", { bubbles: true }));
    document.dispatchEvent(new PointerEvent("pointercancel"));
    await settle();
    input.focus();
    await settle();
    expect(tip()!.textContent).toContain("How many units");
  });

  it("does not show when a press moves the focus into the row", async () => {
    const root = mount({ description: "How many units" });
    const input = root.querySelector("input")!;
    input.dispatchEvent(new PointerEvent("pointerdown", { bubbles: true }));
    input.focus();
    await settle();
    expect(tip()).toBeNull();
  });

  it("opens on a tap on a touch screen", async () => {
    touchScreen();
    const root = mount({ description: "How many units" });
    await nextTick();
    expect(document.body.textContent).not.toContain("How many units");
    label(root).click();
    await settle();
    expect(document.body.textContent).toContain("How many units");
    expect(label(root).hasAttribute("aria-expanded")).toBe(false);

    label(root).click();
    await settle(50);
    expect(document.querySelector('[data-slot="content"]')).toBeNull();
  });

  it("draws no popover on a touch screen without a description, even for a cut-off label", async () => {
    touchScreen();
    Object.defineProperty(HTMLElement.prototype, "scrollWidth", {
      configurable: true,
      get: () => 500,
    });
    const root = mount({ label: "A label far too long for its column" });
    await nextTick();
    label(root).click();
    await settle();
    expect(document.querySelector('[data-slot="content"]')).toBeNull();
  });
});

describe("the error ring", () => {
  it("turns the box's focus ring and its control red with `error`", () => {
    const box = mount({ error: true }).querySelector(".field-box")!;
    expect(box.hasAttribute("data-error")).toBe(true);
    expect(box.className).toContain("focus-within:ring-outline-red-3");
  });

  it("keeps the gray ring without it", () => {
    const box = mount({}).querySelector(".field-box")!;
    expect(box.hasAttribute("data-error")).toBe(false);
    expect(box.className).toContain("focus-within:ring-outline-gray-3");
    expect(box.className).not.toContain("ring-outline-red-3");
  });
});
