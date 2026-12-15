// A Barcode field shows the code in its input and draws the bars again from it; it commits desk's markup on blur
// or Enter, keeps an invalid code as typed text with a message, and never rewrites a value nobody edited.
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { createApp, h, nextTick, reactive, ref } from "vue";
import type { App } from "vue";
import BarcodeField from "../BarcodeField.vue";
import {
  barcodeMarkup,
  barcodeSettings,
  loadJsBarcode,
  readBarcode,
} from "../barcode";
import { DocKey, UpdateKey } from "../types";
import type { FieldMeta } from "../types";

let app: App | undefined;
let host: HTMLElement | undefined;
let deskMarkup: string;

beforeAll(async () => {
  // happy-dom has no canvas; with no text width JsBarcode falls back to 0, as it does in any such browser.
  HTMLCanvasElement.prototype.getContext = (() => ({
    measureText: () => undefined,
  })) as unknown as HTMLCanvasElement["getContext"];
  const jsBarcode = await loadJsBarcode();
  deskMarkup = barcodeMarkup(
    jsBarcode,
    "8901234567890",
    barcodeSettings(undefined, "8901234567890").options,
  );
});

afterEach(() => {
  vi.useRealTimers();
  app?.unmount();
  host?.remove();
  app = host = undefined;
});

const EAN = JSON.stringify({ format: "EAN" });

interface Mount {
  options?: string;
  readOnly?: boolean;
  panel?: boolean;
  error?: string;
  row?: Record<string, any>;
  /** The record, provided as `DocKey`; the host writes each value to it, as a FormLayout or panel row does. */
  doc?: Record<string, any>;
}

function mount(start: string | null, settings: Mount = {}) {
  const model = ref(start);
  const updates: unknown[] = [];
  const changes: unknown[] = [];
  const companion = vi.fn();
  const field: FieldMeta = {
    fieldname: "barcode",
    fieldtype: "Barcode",
    label: "Item barcode",
    options: settings.options,
    readOnly: settings.readOnly,
  };
  host = document.createElement("div");
  document.body.appendChild(host);
  app = createApp({
    render: () =>
      h(BarcodeField, {
        field,
        modelValue: model.value,
        panel: settings.panel,
        error: settings.error,
        row: settings.row,
        "onUpdate:modelValue": (value: string | null) => {
          updates.push(value);
          model.value = value;
          if (settings.doc) settings.doc.barcode = value;
        },
        onChange: (value: unknown) => changes.push(value),
      }),
  });
  app.provide(UpdateKey, companion);
  if (settings.doc) app.provide(DocKey, ref(settings.doc));
  app.mount(host);
  return { root: host, model, updates, changes, companion };
}

const input = (root: HTMLElement) =>
  root.querySelector("input") as HTMLInputElement;
const bars = (root: ParentNode) =>
  root.querySelector<SVGSVGElement>("[data-slot=bars]");

async function type(root: HTMLElement, text: string) {
  input(root).value = text;
  input(root).dispatchEvent(new Event("input"));
  await nextTick();
}

/** Enter or a blur after an edit: the input's native `change`. */
async function commit(root: HTMLElement) {
  input(root).dispatchEvent(new Event("change"));
  // The commit waits for JsBarcode's load, already settled here.
  for (let tick = 0; tick < 3; tick++) await nextTick();
}

describe("BarcodeField on a form", () => {
  it("asks for a code when empty, with no bars area", () => {
    const { root } = mount(null);
    expect(input(root).placeholder).toBe("Enter or scan a code");
    expect(root.querySelector(".lucide-barcode")).not.toBeNull();
    expect(bars(root)).toBeNull();
  });

  it("shows the code of a value saved in desk and draws its bars again", async () => {
    const { root, updates } = mount(deskMarkup);
    await nextTick();
    expect(input(root).value).toBe("8901234567890");
    const drawn = bars(root)!;
    expect(drawn.querySelectorAll("rect").length).toBeGreaterThan(10);
    expect(drawn.hasAttribute("data-barcode-value")).toBe(false);
    expect(updates).toEqual([]);
  });

  it("draws a raw stored code and does not rewrite it", async () => {
    const { root, updates, changes } = mount("ABC-123");
    await nextTick();
    expect(input(root).value).toBe("ABC-123");
    expect(bars(root)!.querySelectorAll("rect").length).toBeGreaterThan(10);
    await commit(root);
    expect(updates).toEqual([]);
    expect(changes).toEqual([]);
  });

  it("commits desk's markup for a typed code", async () => {
    const { root, updates, changes } = mount(null);
    await type(root, "ABC-123");
    await commit(root);
    expect(changes).toHaveLength(1);
    const [value] = changes as string[];
    expect(value.startsWith("<svg")).toBe(true);
    expect(value).toContain('data-barcode-value="ABC-123"');
    expect(value).toContain('width="100%"');
    expect(updates.at(-1)).toBe(value);
  });

  it("writes each keystroke at once and redraws", async () => {
    const { root, updates } = mount(null);
    input(root).value = "ABC";
    input(root).dispatchEvent(new Event("input"));
    // No pause: a row closed by the next press keeps every character.
    expect(readBarcode(updates.at(-1))).toBe("ABC");
    await nextTick();
    expect(bars(root)).not.toBeNull();
  });

  it("keeps an invalid code as text and says why", async () => {
    const { root, changes } = mount(null, { options: EAN });
    await type(root, "89012");
    await commit(root);
    expect(changes).toEqual(["89012"]);
    const message = root.querySelector("[data-slot=error]");
    expect(message?.textContent).toBe("Not a valid EAN-13 code.");
    expect(bars(root)).toBeNull();
  });

  it("draws the host's error instead of its own", async () => {
    const { root } = mount("89012", { options: EAN, error: "Required" });
    await nextTick();
    expect(root.querySelector("[data-slot=error]")?.textContent).toBe(
      "Required",
    );
  });

  it("sets the companion field to the raw code", async () => {
    const options = JSON.stringify({ valueField: "item_code" });
    const { root, companion } = mount(null, { options });
    await type(root, "ABC");
    await commit(root);
    expect(companion).toHaveBeenLastCalledWith("item_code", "ABC");
  });

  it("leaves the companion field alone when a panel row's Escape puts the old code back", async () => {
    const options = JSON.stringify({ valueField: "item_code" });
    const doc = reactive({ barcode: deskMarkup, item_code: "8901234567890" });
    const { root, changes, companion } = mount(deskMarkup, { options, doc });
    await type(root, "ABC");
    // The row's cancel restores the record, then the removed input's `change` comes.
    doc.barcode = deskMarkup;
    await commit(root);
    expect(companion).not.toHaveBeenCalled();
    expect(changes).toEqual([]);
  });

  it("sets the companion field on its own row in a grid cell, not on the record", async () => {
    const options = JSON.stringify({ valueField: "item_code" });
    const row = { name: "row-1", item_code: "OLD" };
    const { root, companion } = mount(null, { options, row });
    await type(root, "ABC");
    await commit(root);
    expect(row.item_code).toBe("ABC");
    expect(companion).not.toHaveBeenCalled();
  });

  it("commits at once when JsBarcode is loaded: a closing row's change comes as the control unmounts", async () => {
    const { root, changes } = mount(null);
    await type(root, "ABC");
    input(root).dispatchEvent(new Event("change"));
    expect(readBarcode(changes.at(-1))).toBe("ABC");
  });

  it("commits null when emptied", async () => {
    const { root, changes } = mount(deskMarkup);
    await type(root, "");
    await commit(root);
    expect(changes).toEqual([null]);
  });
});

describe("BarcodeField read-only", () => {
  it("draws the label and the bars, with no input", async () => {
    const { root } = mount(deskMarkup, { readOnly: true });
    await nextTick();
    expect(input(root)).toBeNull();
    expect(root.textContent).toContain("Item barcode");
    expect(bars(root)!.querySelectorAll("rect").length).toBeGreaterThan(10);
  });

  it("reads a dash when empty", () => {
    const { root } = mount(null, { readOnly: true });
    expect(input(root)).toBeNull();
    expect(
      root.querySelector("[data-slot=read-value]")?.textContent?.trim(),
    ).toBe("—");
  });
});

describe("BarcodeField in a panel row", () => {
  it("is one ghost input line, with no label and no bars under it", async () => {
    const { root } = mount(deskMarkup, { panel: true });
    await nextTick();
    expect(root.querySelectorAll("input")).toHaveLength(1);
    expect(input(root).className).toContain("h-7");
    expect(input(root).value).toBe("8901234567890");
    expect(root.querySelector("label")).toBeNull();
    expect(bars(root)).toBeNull();
    // The icon follows the code, so the code stays where the row's value sits at rest.
    const icon = root.querySelector(".lucide-barcode")!;
    expect(input(root).compareDocumentPosition(icon) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it("floats the bars from the barcode icon", async () => {
    const { root } = mount(deskMarkup, { panel: true });
    await nextTick();
    vi.useFakeTimers();
    const trigger = root.querySelector("[data-slot=barcode-mark]")!;
    // A host may clear a trigger's fill (CRM's side panel does): the mask icon must sit inside it.
    expect(trigger.classList.contains("lucide-barcode")).toBe(false);
    expect(trigger.querySelector(".lucide-barcode")).not.toBeNull();
    trigger.dispatchEvent(
      new PointerEvent("pointerenter", { pointerType: "mouse" }),
    );
    await vi.advanceTimersByTimeAsync(400);
    const card = bars(document.body)!;
    expect(root.contains(card)).toBe(false);
    expect(card.querySelectorAll("rect").length).toBeGreaterThan(10);
  });

  it("asks for a code when empty", () => {
    const { root } = mount(null, { panel: true });
    expect(input(root).placeholder).toBe("Enter a code");
  });
});
