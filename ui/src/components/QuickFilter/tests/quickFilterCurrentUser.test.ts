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

const ASSIGNED_TO: FilterField = {
  label: "Assigned To",
  value: "_assign",
  fieldname: "_assign",
  fieldtype: "Text",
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

async function mount(filters: Filter[], currentUserOption = true, field = OWNER) {
  const host = document.createElement("div");
  document.body.appendChild(host);
  const app = createApp({
    render: () => h(QuickFilter, { doctype: "ToDo", fields: [field], filters, currentUserOption }),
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

describe("QuickFilter on Assigned To", () => {
  it("picks a user, @me first, instead of taking text", async () => {
    await openList(await mount([], true, ASSIGNED_TO));
    await vi.waitFor(() => expect(shownOptions()).toEqual(["@me", "Ann"]));
  });

  it("picks users when a host declares the field without options", async () => {
    await openList(await mount([], true, { ...ASSIGNED_TO, options: undefined }));
    await vi.waitFor(() => expect(shownOptions()).toEqual(["@me", "Ann"]));
    expect(api.searchLinks.mock.calls[0]?.[0]).toBe("User");
  });

  it("shows a stored assignee by their name", async () => {
    api.readLinkTitle.mockResolvedValue("Ann Lee");
    const input = await mount(
      [{ fieldname: "_assign", operator: "like", value: "a1b2c3d4e5" }],
      true,
      ASSIGNED_TO
    );
    await vi.waitFor(() => expect(input.value).toBe("Ann Lee"));
    expect(api.readLinkTitle).toHaveBeenCalledWith("User", "a1b2c3d4e5");
  });
});
