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

import IconPicker from "../IconPicker.vue";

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

async function render(value: string | null = null) {
  const picked: string[] = [];
  const current = ref(value);
  host = document.createElement("div");
  document.body.appendChild(host);
  app = createApp({
    render: () =>
      h(
        IconPicker,
        {
          value: current.value,
          onPick: (name: string) => {
            picked.push(name);
            current.value = name;
          },
        },
        {
          default: () =>
            h("button", { type: "button", "data-testid": "trigger" }, "Icon"),
        }
      ),
  });
  app.mount(host);
  await settle();
  host.querySelector<HTMLButtonElement>("[data-testid=trigger]")!.click();
  await settle();
  const search = document.querySelector<HTMLInputElement>(
    "input[aria-label='Search icons']"
  )!;
  return { picked, search };
}

function cell(name: string) {
  return document.querySelector<HTMLButtonElement>(
    `[data-slot=icon-grid] [data-icon="${name}"]`
  );
}

function highlighted() {
  return document.querySelector<HTMLElement>(
    "[data-slot=icon-grid] [data-highlighted]"
  )?.dataset.icon;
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

describe("IconPicker", () => {
  it("opens from its trigger with a search row and the common icons", async () => {
    const { search } = await render();
    expect(search.closest("[data-slot=search]")).not.toBeNull();
    expect(document.activeElement).toBe(search);
    expect(cell("mail")).not.toBeNull();
    expect(cell("mail-open")).toBeNull();
  });

  it("emits the bare name of a clicked icon and closes", async () => {
    const { picked } = await render();
    cell("folder")!.click();
    await settle();
    expect(picked).toEqual(["folder"]);
    expect(document.querySelector("[data-slot=icon-grid]")).toBeNull();
  });

  it("draws the current icon selected", async () => {
    await render("star");
    expect(cell("star")!.getAttribute("aria-selected")).toBe("true");
    expect(cell("mail")!.getAttribute("aria-selected")).toBe("false");
  });

  it("searches every icon in the sprite", async () => {
    const { search } = await render();
    await type(search, "open");
    expect(cell("mail-open")).not.toBeNull();
    expect(cell("folder")).toBeNull();
  });

  it("says so when nothing matches", async () => {
    const { search } = await render();
    await type(search, "zebra");
    expect(
      document.querySelector("[data-slot=icon-grid]")!.textContent
    ).toContain("No icon matches “zebra”");
  });

  it("picks the first match on Enter", async () => {
    const { search, picked } = await render();
    await type(search, "map");
    await press(search, "Enter");
    expect(picked).toEqual(["map-pin"]);
  });

  it("moves through the grid with the arrow keys", async () => {
    const { search, picked } = await render();
    await press(search, "ArrowRight");
    expect(highlighted()).toBe("activity");
    await press(search, "ArrowRight");
    expect(highlighted()).toBe("clock");
    await press(search, "ArrowDown");
    expect(highlighted()).toBe("paperclip");
    await press(search, "ArrowLeft");
    expect(highlighted()).toBe("sticky-note");
    await press(search, "ArrowUp");
    expect(highlighted()).toBe("activity");
    expect(search.getAttribute("aria-activedescendant")).toBe(
      cell("activity")!.id
    );
    await press(search, "Enter");
    expect(picked).toEqual(["activity"]);
  });

  it("starts the arrow keys at the current icon", async () => {
    const { search } = await render("star");
    await press(search, "ArrowDown");
    expect(highlighted()).toBe("send");
  });

  it("shows the site's Custom Icons first, in their own section", async () => {
    customAnswer.value = { icons: [customIcon("acme-logo")], has_more: false };
    const { search, picked } = await render();
    const labels = [
      ...document.querySelectorAll("[data-slot=icon-grid] [role=group]"),
    ].map((group) => group.getAttribute("aria-label"));
    expect(labels).toEqual(["Custom", "Lucide"]);
    await type(search, "acme");
    await press(search, "Enter");
    expect(picked).toEqual(["acme-logo"]);
  });
});
