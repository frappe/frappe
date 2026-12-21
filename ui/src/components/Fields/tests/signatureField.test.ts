// A Signature field shows the stored PNG data URL and signs in a pad (a Dialog here) that commits
// only on Save. happy-dom has no 2D canvas context, so the pad tracks strokes without drawing them.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createApp, h, nextTick, ref } from "vue";
import type { App } from "vue";
import { Button } from "frappe-ui";
import SignatureField from "../SignatureField.vue";
import { fitScale, inkBounds, keptScale, savedSignature } from "../signature";

const SIGNED =
  "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==";
const DRAWN = "data:image/png;base64,drawn";

let app: App | undefined;
let host: HTMLElement | undefined;

beforeEach(() => {
  vi.spyOn(HTMLCanvasElement.prototype, "toDataURL").mockReturnValue(DRAWN);
});

afterEach(() => {
  vi.restoreAllMocks();
  app?.unmount();
  host?.remove();
  document.body.innerHTML = "";
  app = undefined;
  host = undefined;
});

function mount(
  value: string | null,
  options: { readOnly?: boolean; panel?: boolean; reqd?: boolean; globalButton?: boolean } = {}
) {
  const model = ref(value);
  const onInput = vi.fn((next: string | null) => (model.value = next));
  const onChange = vi.fn();
  host = document.createElement("div");
  document.body.appendChild(host);
  app = createApp({
    render: () =>
      h(SignatureField, {
        field: {
          fieldname: "customer_signature",
          fieldtype: "Signature",
          label: "Customer signature",
          readOnly: options.readOnly,
          reqd: options.reqd,
        },
        modelValue: model.value,
        panel: options.panel,
        "onUpdate:modelValue": onInput,
        onChange,
      }),
  });
  // An app that registers frappe-ui's Button globally, as CRM does.
  if (options.globalButton) app.component("Button", Button);
  app.mount(host);
  return { root: host, model, onInput, onChange };
}

const control = (root: HTMLElement) =>
  root.querySelector<HTMLElement>("[data-slot=control]")!;
const canvas = () =>
  document.body.querySelector<HTMLCanvasElement>("[data-signature-canvas]");
const buttonNamed = (label: string) =>
  [...document.body.querySelectorAll<HTMLButtonElement>("button")].find(
    (button) => button.textContent?.trim() === label
  )!;

async function openPadFrom(element: HTMLElement) {
  element.click();
  await vi.waitFor(() => expect(canvas()).not.toBeNull());
}

function stroke(target: HTMLCanvasElement) {
  const at = (type: string, x: number) =>
    target.dispatchEvent(
      new PointerEvent(type, {
        pointerId: 1,
        button: 0,
        clientX: x,
        clientY: 20,
        bubbles: true,
      })
    );
  at("pointerdown", 10);
  at("pointermove", 30);
  at("pointermove", 50);
  at("pointerup", 50);
}

describe("an empty Signature field", () => {
  it('reads "Add signature" with a pen, as an input row', () => {
    const { root } = mount(null, { reqd: true });
    const input = root.querySelector("input")!;
    expect(input.placeholder).toBe("Add signature");
    expect(input.readOnly).toBe(true);
    expect(root.querySelector(".lucide-pen-line")).not.toBeNull();
    expect(root.querySelector("label")?.textContent).toContain(
      "Customer signature"
    );
    expect(root.querySelector("img")).toBeNull();
  });

  it("opens the pad on a click", async () => {
    const { root } = mount(null);
    await openPadFrom(root.querySelector("input")!);
    expect(document.body.querySelector("[role=dialog]")?.textContent).toContain(
      "Customer signature"
    );
  });

  it("opens the pad on Enter", async () => {
    const { root } = mount(null);
    root
      .querySelector("input")!
      .dispatchEvent(
        new KeyboardEvent("keydown", { key: "Enter", bubbles: true })
      );
    await vi.waitFor(() => expect(canvas()).not.toBeNull());
  });

  it("reads a dash and opens nothing when read-only", async () => {
    const { root } = mount(null, { readOnly: true });
    const input = root.querySelector("input")!;
    expect(input.placeholder).toBe("—");
    expect(root.querySelector(".lucide-pen-line")).toBeNull();
    input.click();
    await new Promise((resolve) => setTimeout(resolve, 50));
    expect(canvas()).toBeNull();
  });
});

describe("a signed Signature field", () => {
  it("shows the stored data URL as the field, under its label", () => {
    const { root } = mount(SIGNED);
    const image = root.querySelector("img")!;
    expect(image.getAttribute("src")).toBe(SIGNED);
    expect(image.className).toContain("dark:invert");
    expect(root.querySelector("label")?.textContent).toContain(
      "Customer signature"
    );
    expect(root.querySelector("input")).toBeNull();
  });

  it("clears with × and commits null to both events", async () => {
    const { root, model, onInput, onChange } = mount(SIGNED);
    root.querySelector<HTMLElement>("[data-slot=clear]")!.click();
    await nextTick();
    expect(onInput).toHaveBeenCalledWith(null);
    expect(onChange).toHaveBeenCalledWith(null);
    expect(model.value).toBeNull();
    expect(root.querySelector("input")?.placeholder).toBe("Add signature");
  });

  it("keeps a read-only signature without buttons or a pad", async () => {
    const { root } = mount(SIGNED, { readOnly: true });
    expect(root.querySelector("img")?.getAttribute("src")).toBe(SIGNED);
    expect(root.querySelector("[data-slot=clear]")).toBeNull();
    expect(root.querySelector("button")).toBeNull();
    expect(control(root).tagName).toBe("DIV");
    control(root).click();
    await new Promise((resolve) => setTimeout(resolve, 50));
    expect(canvas()).toBeNull();
  });
});

describe("the signature pad", () => {
  it("saves what was drawn as a PNG data URL", async () => {
    const { root, onInput, onChange } = mount(null);
    await openPadFrom(root.querySelector("input")!);
    stroke(canvas()!);
    buttonNamed("Save").click();
    await nextTick();
    expect(HTMLCanvasElement.prototype.toDataURL).toHaveBeenCalledWith(
      "image/png"
    );
    expect(onInput).toHaveBeenCalledWith(DRAWN);
    expect(onChange).toHaveBeenCalledWith(DRAWN);
  });

  it("clears the field when Save follows Clear", async () => {
    const { root, onChange } = mount(SIGNED);
    await openPadFrom(control(root));
    buttonNamed("Clear").click();
    buttonNamed("Save").click();
    await nextTick();
    expect(onChange).toHaveBeenCalledWith(null);
  });

  it("commits nothing on Save with nothing changed, or on Cancel after drawing", async () => {
    const { root, onChange } = mount(SIGNED);
    await openPadFrom(control(root));
    buttonNamed("Save").click();
    await vi.waitFor(() => expect(canvas()).toBeNull());
    await openPadFrom(control(root));
    stroke(canvas()!);
    buttonNamed("Cancel").click();
    await nextTick();
    expect(onChange).not.toHaveBeenCalled();
  });
});

describe("a Signature panel row", () => {
  it('is one line with the pen and "Add signature" when empty', async () => {
    const { root } = mount(null, { panel: true });
    expect(root.querySelector(".h-7")).not.toBeNull();
    expect(root.querySelector("input")).toBeNull();
    expect(control(root).textContent).toContain("Add signature");
    expect(root.querySelector("[data-slot=clear]")).toBeNull();
    await openPadFrom(control(root));
  });

  it("draws the signature at row height with a × that clears", async () => {
    const { root, onChange } = mount(SIGNED, { panel: true });
    const image = root.querySelector("img")!;
    expect(image.getAttribute("src")).toBe(SIGNED);
    expect(image.className).toContain("h-5");
    root.querySelector<HTMLElement>("[data-slot=clear]")!.click();
    await nextTick();
    expect(onChange).toHaveBeenCalledWith(null);
  });

  it("is a disabled button when read-only", () => {
    const { root } = mount(SIGNED, { panel: true, readOnly: true });
    expect(control(root).tagName).toBe("BUTTON");
    expect(control(root).hasAttribute("disabled")).toBe(true);
    expect(root.querySelector("[data-slot=clear]")).toBeNull();
  });
});

describe("an app with frappe-ui's Button registered globally", () => {
  it("still draws the signed box and the panel row as native buttons", () => {
    for (const panel of [false, true]) {
      const { root } = mount(SIGNED, { panel, globalButton: true });
      expect(control(root).tagName).toBe("BUTTON");
      expect(control(root).className).not.toContain("h-7 text-base px-2");
      app!.unmount();
      host!.remove();
      app = undefined;
    }
  });
});

describe("signature helpers", () => {
  it("crops to the ink with a margin, kept inside the image, and finds none on a blank pad", () => {
    const width = 10;
    const height = 6;
    const data = new Uint8ClampedArray(width * height * 4);
    const ink = (x: number, y: number) => (data[(y * width + x) * 4 + 3] = 255);
    ink(3, 2);
    ink(6, 3);
    expect(inkBounds({ data, width, height }, 1)).toEqual({ x: 2, y: 1, width: 6, height: 4 });
    expect(inkBounds({ data, width, height }, 5)).toEqual({ x: 0, y: 0, width: 10, height: 6 });
    expect(inkBounds({ data: new Uint8ClampedArray(width * height * 4), width, height }, 1)).toBeNull();
  });

  it("keeps strokes whole when the pad narrows: scaled down only once the pad would cut them", () => {
    // A 600 × 180 pad at a pixel ratio of 2, with ink up to x 500 and y 90 in CSS pixels.
    const width = 1200;
    const height = 360;
    const data = new Uint8ClampedArray(width * height * 4);
    data[(179 * width + 999) * 4 + 3] = 255;
    const pixels = { data, width, height };
    const from = { width: 600, height: 180 };
    expect(keptScale(pixels, from, { width: 520, height: 180 })).toBe(1);
    expect(keptScale(pixels, from, { width: 250, height: 180 })).toBe(0.5);
    expect(keptScale({ data: new Uint8ClampedArray(16), width: 2, height: 2 }, from, { width: 10, height: 10 })).toBe(1);
  });

  it("keeps the old value until the pad is touched, then saves the drawing or null", () => {
    const exportImage = () => DRAWN;
    expect(savedSignature(null, SIGNED, exportImage)).toBe(SIGNED);
    expect(
      savedSignature({ isTouched: false, hasInk: true }, SIGNED, exportImage)
    ).toBe(SIGNED);
    expect(
      savedSignature({ isTouched: true, hasInk: true }, SIGNED, exportImage)
    ).toBe(DRAWN);
    expect(
      savedSignature({ isTouched: true, hasInk: false }, SIGNED, exportImage)
    ).toBeNull();
  });

  it("fits a stored image into the pad without enlarging it", () => {
    expect(
      fitScale({ width: 1000, height: 360 }, { width: 500, height: 180 })
    ).toBe(0.5);
    expect(
      fitScale({ width: 300, height: 100 }, { width: 500, height: 180 })
    ).toBe(1);
    expect(fitScale({ width: 0, height: 0 }, { width: 500, height: 180 })).toBe(
      1
    );
  });
});
