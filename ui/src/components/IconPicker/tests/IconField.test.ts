import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createApp, h, ref } from "vue";
import type { App } from "vue";
import {
  customAnswer,
  customIcon,
  fakeCreateResource,
  settle,
  stubSpriteFetch,
} from "./iconTestServer";

const { createResource } = vi.hoisted(() => ({ createResource: vi.fn() }));
vi.mock("frappe-ui", async (original) => ({
  ...(await original<object>()),
  createResource,
}));

import IconField from "../../Fields/IconField.vue";
import ReadOnlyField from "../../Fields/ReadOnlyField.vue";
import { getFieldComponent } from "../../Fields/fieldTypes";
import { resetIcons } from "../iconSource";

let app: App | undefined;
let host: HTMLElement | undefined;

beforeEach(() => {
  createResource.mockImplementation(fakeCreateResource);
  customAnswer.value = undefined;
  stubSpriteFetch();
});

afterEach(() => {
  app?.unmount();
  host?.remove();
  resetIcons();
  vi.unstubAllGlobals();
});

async function render(start: string | null, readOnly = false) {
  const doc = ref(start);
  const committed: unknown[] = [];
  host = document.createElement("div");
  document.body.appendChild(host);
  app = createApp({
    render: () =>
      h(IconField, {
        field: {
          fieldname: "icon",
          fieldtype: "Icon",
          label: "Icon",
          readOnly,
        },
        modelValue: doc.value,
        "onUpdate:modelValue": (value: string | null) => (doc.value = value),
        onChange: (value: unknown) => committed.push(value),
      }),
  });
  app.mount(host);
  await settle();
  const input = host.querySelector<HTMLInputElement>(
    "input[data-slot=control]"
  )!;
  return { doc, committed, input };
}

function grid() {
  return document.querySelector("[data-icon-field-grid]");
}

function cell(name: string) {
  return document.querySelector<HTMLButtonElement>(
    `[data-icon-field-grid] [data-icon="${name}"]`
  );
}

async function type(input: HTMLInputElement, text: string) {
  input.value = text;
  input.dispatchEvent(new Event("input"));
  await settle();
}

async function press(input: HTMLInputElement, key: string) {
  input.dispatchEvent(
    new KeyboardEvent("keydown", { key, bubbles: true, cancelable: true })
  );
  await settle();
}

describe("IconField", () => {
  it("is the control for the Icon fieldtype", () => {
    expect(getFieldComponent("Icon")).toBe(IconField);
  });

  it("shows the stored icon and its name", async () => {
    const { input } = await render("mail");
    expect(input.value).toBe("mail");
    expect(host!.querySelector("use")!.getAttribute("href")).toBe("#icon-mail");
  });

  it("opens the grid on a click, with no second search line", async () => {
    const { input } = await render(null);
    input.click();
    await settle();
    expect(cell("mail")).not.toBeNull();
    expect(grid()!.querySelector("input")).toBeNull();
  });

  it("filters the grid as the person types in the field", async () => {
    const { input } = await render("folder");
    await type(input, "open");
    expect(cell("mail-open")).not.toBeNull();
    expect(cell("folder")).toBeNull();
  });

  it("stores the bare name of a clicked icon", async () => {
    const { input, doc, committed } = await render(null);
    input.click();
    await settle();
    cell("star")!.click();
    await settle();
    expect(doc.value).toBe("star");
    expect(committed).toEqual(["star"]);
    expect(input.value).toBe("star");
    expect(grid()).toBeNull();
  });

  it("picks with the arrow keys and Enter", async () => {
    const { input, doc } = await render(null);
    await press(input, "ArrowDown");
    expect(grid()).not.toBeNull();
    await press(input, "ArrowDown");
    await press(input, "ArrowRight");
    await press(input, "Enter");
    expect(doc.value).toBe("clock");
  });

  it("picks the first match of a search on Enter", async () => {
    const { input, doc } = await render(null);
    await type(input, "map");
    await press(input, "Enter");
    expect(doc.value).toBe("map-pin");
  });

  it("stores a Custom Icon by its icon_name", async () => {
    customAnswer.value = { icons: [customIcon("acme-logo")], has_more: false };
    const { input, doc } = await render(null);
    await type(input, "acme");
    await press(input, "Enter");
    expect(doc.value).toBe("acme-logo");
  });

  it("keeps the value when the person leaves a search unpicked", async () => {
    const { input, doc, committed } = await render("mail");
    await type(input, "sta");
    input.dispatchEvent(new FocusEvent("blur"));
    await settle();
    expect(doc.value).toBe("mail");
    expect(committed).toEqual([]);
    expect(input.value).toBe("mail");
  });

  it("clears the value when the person empties the field and leaves", async () => {
    const { input, doc, committed } = await render("mail");
    await type(input, "");
    input.dispatchEvent(new FocusEvent("blur"));
    await settle();
    expect(doc.value).toBeNull();
    expect(committed).toEqual([null]);
  });

  it("draws the icon in a form's read view", async () => {
    host = document.createElement("div");
    document.body.appendChild(host);
    app = createApp({
      render: () =>
        h(ReadOnlyField, {
          field: {
            fieldname: "icon",
            fieldtype: "Icon",
            label: "Icon",
            readOnly: true,
          },
          modelValue: "star",
        }),
    });
    app.mount(host);
    await settle();
    expect(
      host.querySelector("[data-slot=read-value] use")!.getAttribute("href")
    ).toBe("#icon-star");
    expect(host.textContent).toContain("star");
  });

  it("opens nothing when read-only", async () => {
    const { input } = await render("mail", true);
    expect(input.disabled).toBe(true);
    input.click();
    await settle();
    expect(grid()).toBeNull();
  });
});
