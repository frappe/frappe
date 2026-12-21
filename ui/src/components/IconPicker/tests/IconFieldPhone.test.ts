import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createApp, h, ref } from "vue";
import type { App } from "vue";
import {
  customAnswer,
  fakeCreateResource,
  settle,
  stubSpriteFetch,
} from "./iconTestServer";

const { createResource } = vi.hoisted(() => ({ createResource: vi.fn() }));
vi.mock("frappe-ui", async (original) => ({
  ...(await original<object>()),
  createResource,
}));
vi.mock("../../../composables/usePhone", async () => {
  const { ref } = await import("vue");
  return { usePhone: () => ref(true) };
});

import IconField from "../../Fields/IconField.vue";

let app: App | undefined;
let host: HTMLElement | undefined;

beforeEach(() => {
  createResource.mockImplementation(fakeCreateResource);
  customAnswer.value = { icons: [], has_more: false };
  stubSpriteFetch();
});

afterEach(() => {
  app?.unmount();
  host?.remove();
  vi.unstubAllGlobals();
});

async function openSheet(start: string | null, reqd = false) {
  const doc = ref(start);
  const committed: unknown[] = [];
  host = document.createElement("div");
  document.body.appendChild(host);
  app = createApp({
    render: () =>
      h(IconField, {
        field: { fieldname: "icon", fieldtype: "Icon", label: "Icon", reqd },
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
  expect(input.readOnly).toBe(true);
  input.click();
  await settle();
  return { doc, committed };
}

function clearButton() {
  return document.querySelector<HTMLButtonElement>("[data-slot=clear]");
}

describe("IconField on a phone", () => {
  it("opens the picker in a sheet, which picks a bare name", async () => {
    const { doc } = await openSheet("mail");
    document.querySelector<HTMLButtonElement>('[data-icon="star"]')!.click();
    await settle();
    expect(doc.value).toBe("star");
  });

  it("clears an optional field from the sheet", async () => {
    const { doc, committed } = await openSheet("mail");
    clearButton()!.click();
    await settle();
    expect(doc.value).toBeNull();
    expect(committed).toEqual([null]);
  });

  it("offers no Clear for a required field or an empty one", async () => {
    await openSheet("mail", true);
    expect(clearButton()).toBeNull();
    app!.unmount();
    host!.remove();
    await openSheet(null);
    expect(clearButton()).toBeNull();
  });
});
