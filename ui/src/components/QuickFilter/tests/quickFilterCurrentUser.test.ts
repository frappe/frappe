// With `currentUserOption`, a quick filter on a User link offers `@me` and shows a stored `@me` as
// itself; without it, nothing extra.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createApp, h, nextTick } from "vue";
import type { App } from "vue";

const api = vi.hoisted(() => ({ meta: null as any, readLinkTitle: vi.fn(), searchLinks: vi.fn() }));
vi.mock("../../../composables/useDoctypeMeta", async () => {
  const { ref } = await import("vue");
  api.meta = ref({ name: "ToDo", fields: [] });
  return { useDoctypeMeta: () => ({ meta: api.meta }) };
});
vi.mock("../../Link/readLinkTitle", () => ({ readLinkTitle: api.readLinkTitle }));
vi.mock("../../Link/searchLinks", () => ({ searchLinks: api.searchLinks }));

import QuickFilter from "../QuickFilter.vue";
import { resetLinkTitles } from "../../Link/useLinkTitle";
import type { Filter, FilterField } from "../../Filter/types";

const OWNER: FilterField = {
  label: "Owner",
  value: "owner",
  fieldname: "owner",
  fieldtype: "Link",
  options: "User",
};

const apps: App[] = [];

beforeEach(() => {
  resetLinkTitles();
  api.readLinkTitle.mockReset().mockResolvedValue(null);
  api.searchLinks.mockReset().mockResolvedValue([{ value: "ann@example.com", label: "Ann" }]);
});

afterEach(() => {
  for (const app of apps.splice(0)) app.unmount();
  document.body.innerHTML = "";
});

async function mount(filters: Filter[], currentUserOption = true) {
  const host = document.createElement("div");
  document.body.appendChild(host);
  const app = createApp({
    render: () => h(QuickFilter, { doctype: "ToDo", fields: [OWNER], filters, currentUserOption }),
  });
  app.mount(host);
  apps.push(app);
  await nextTick();
  return host.querySelector<HTMLInputElement>("input")!;
}

async function openList(input: HTMLInputElement) {
  input.focus();
  input.click();
}

const shownOptions = () =>
  [...document.querySelectorAll("[role=option]")].map((o) => o.textContent?.trim());

describe("QuickFilter on a User link", () => {
  it("lists @me first with currentUserOption", async () => {
    await openList(await mount([]));
    await vi.waitFor(() => expect(shownOptions()).toEqual(["@me", "Ann"]));
  });

  it("lists only the users without it", async () => {
    await openList(await mount([], false));
    await vi.waitFor(() => expect(shownOptions()).toEqual(["Ann"]));
  });

  it("shows a stored @me as @me, without looking up a User named @me", async () => {
    const input = await mount([{ fieldname: "owner", operator: "equals", value: "@me" }]);
    await new Promise((resolve) => setTimeout(resolve));
    expect(input.value).toBe("@me");
    expect(api.readLinkTitle).not.toHaveBeenCalled();
  });
});
