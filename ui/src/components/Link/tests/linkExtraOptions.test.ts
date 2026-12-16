// A Link's `extraOptions` lead its list while their label holds the typed text; a value among them
// shows its label and is never looked up as a record.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createApp, h, nextTick, reactive } from "vue";
import type { App, Component } from "vue";

const api = vi.hoisted(() => ({ readLinkTitle: vi.fn(), searchLinks: vi.fn() }));
vi.mock("../readLinkTitle", () => ({ readLinkTitle: api.readLinkTitle }));
vi.mock("../searchLinks", () => ({ searchLinks: api.searchLinks }));

import Link from "../Link.vue";
import LinkField from "../../Fields/LinkField.vue";
import { RecordLinkKey } from "../../Fields/types";
import { resetLinkTitles } from "../useLinkTitle";

const ME = [{ label: "@me", value: "@me" }];
const USERS = [
  { value: "ann@example.com", label: "Ann" },
  { value: "bob@example.com", label: "Bob" },
];

const apps: App[] = [];

beforeEach(() => {
  resetLinkTitles();
  api.readLinkTitle.mockReset().mockImplementation(async (_doctype: string, name: string) => name);
  api.searchLinks
    .mockReset()
    .mockImplementation(async (_doctype: string, { txt }: { txt: string }) =>
      USERS.filter((row) => row.label.toLowerCase().includes(txt))
    );
});

afterEach(() => {
  for (const app of apps.splice(0)) app.unmount();
  document.body.innerHTML = "";
});

const pastDebounce = () => new Promise((resolve) => setTimeout(resolve, 350));

async function mount(component: Component, props: Record<string, unknown>) {
  const state = reactive({ open: false, ...props });
  const host = document.createElement("div");
  document.body.appendChild(host);
  const app = createApp({
    render: () =>
      h(component, { ...state, "onUpdate:open": (open: boolean) => (state.open = open) }),
  });
  app.provide(RecordLinkKey, { href: (doctype, name) => `/${doctype}/${name}`, open: () => {} });
  app.mount(host);
  apps.push(app);
  await pastDebounce();
  return { state, host, input: host.querySelector<HTMLInputElement>("input")! };
}

function shownOptions(): string[] {
  return [...document.querySelectorAll<HTMLElement>("[role=option]")].map(
    (option) => option.textContent?.trim() ?? ""
  );
}

async function type(input: HTMLInputElement, text: string) {
  input.value = text;
  input.dispatchEvent(new Event("input", { bubbles: true }));
  await pastDebounce();
}

describe("Link extraOptions", () => {
  it("lists them above the search's options", async () => {
    const { state } = await mount(Link, { doctype: "User", extraOptions: ME });
    state.open = true;
    await vi.waitFor(() => expect(shownOptions()).toEqual(["@me", "Ann", "Bob"]));
  });

  it("keeps one while its label holds the typed text, and drops it otherwise", async () => {
    const { state, input } = await mount(Link, { doctype: "User", extraOptions: ME });
    state.open = true;
    await nextTick();
    await type(input, "@m");
    await vi.waitFor(() => expect(shownOptions()).toEqual(["@me"]));
    await type(input, "an");
    await vi.waitFor(() => expect(shownOptions()).toEqual(["Ann"]));
  });

  it("shows a chosen one by its label without reading a title", async () => {
    const { input } = await mount(Link, {
      doctype: "User",
      extraOptions: ME,
      modelValue: "@me",
    });
    expect(input.value).toBe("@me");
    expect(api.readLinkTitle).not.toHaveBeenCalled();
  });
});

describe("LinkField extraOptions", () => {
  const field = { fieldname: "owner", fieldtype: "Link", options: "User" };

  it("shows a chosen one by its label, with no title read and no record arrow", async () => {
    const { host, input } = await mount(LinkField, {
      field,
      modelValue: "@me",
      extraOptions: ME,
    });
    expect(input.value).toBe("@me");
    expect(api.readLinkTitle).not.toHaveBeenCalled();
    expect(host.querySelector("[data-slot=redirect]")).toBeNull();
  });

  it("offers nothing extra without them", async () => {
    const { state } = await mount(LinkField, { field, modelValue: null });
    state.open = true;
    await vi.waitFor(() => expect(shownOptions()).toEqual(["Ann", "Bob"]));
  });
});
