// A saved `in` filter shows its records by title before any search returns them, as a single Link
// value does. Values the search, an extra option or an ID-labelled field already label read nothing.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createApp, h, nextTick } from "vue";
import type { App } from "vue";

const api = vi.hoisted(() => ({ readLinkTitle: vi.fn() }));
vi.mock("../../Link/readLinkTitle", () => ({ readLinkTitle: api.readLinkTitle }));

import MultiLinkInput from "../MultiLinkInput.vue";
import { resetLinkTitles, useLinkTitle } from "../../Link/useLinkTitle";
import type { FilterField } from "../types";

const OWNER: FilterField = {
  label: "Created By",
  value: "owner",
  fieldname: "owner",
  fieldtype: "Link",
  options: "User",
};
const USER_TITLES: Record<string, string> = { a1b2c3d4e5: "Ann Lee", f6g7h8i9j0: "Ravi Kumar" };

const apps: App[] = [];
let searched: string[];

beforeEach(() => {
  resetLinkTitles();
  api.readLinkTitle
    .mockReset()
    .mockImplementation(async (doctype: string, name: string) =>
      doctype === "User" ? USER_TITLES[name] ?? name : name
    );
  searched = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (_url: string, init: RequestInit) => {
      searched.push(String(init.body));
      const message = [{ value: "f6g7h8i9j0", label: "Ravi Kumar" }];
      return new Response(JSON.stringify({ message }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      });
    })
  );
});

afterEach(() => {
  for (const app of apps.splice(0)) app.unmount();
  document.body.innerHTML = "";
  vi.unstubAllGlobals();
});

const settle = async () => {
  for (let tick = 0; tick < 3; tick++) await nextTick();
  await new Promise((resolve) => setTimeout(resolve));
};

const shownOptions = () =>
  [...document.querySelectorAll("[role=option]")].map((o) => o.textContent?.trim());

async function mount(modelValue: string[], props: Record<string, unknown> = {}) {
  const host = document.createElement("div");
  document.body.appendChild(host);
  const app = createApp({
    render: () => h(MultiLinkInput, { field: OWNER, modelValue, ...props }),
  });
  app.mount(host);
  apps.push(app);
  await settle();
  return host;
}

describe("MultiLinkInput titles for selected values", () => {
  it("shows a saved value's title before the picker opens, without a search", async () => {
    const host = await mount(["a1b2c3d4e5"]);
    expect(host.querySelector("button")!.textContent).toContain("Ann Lee");
    expect(api.readLinkTitle).toHaveBeenCalledWith("User", "a1b2c3d4e5");
    expect(searched).toEqual([]);
  });

  it("lists every selected value by title, and reads none the search already labelled", async () => {
    const host = await mount(["a1b2c3d4e5", "f6g7h8i9j0"]);
    host.querySelector<HTMLElement>("button")!.click();
    await vi.waitFor(() => expect(shownOptions()).toEqual(["Ravi Kumar", "Ann Lee"]));
    expect(searched).toHaveLength(1);
    // Both were read on mount, before the search returned; a later mount reads neither again.
    await mount(["a1b2c3d4e5", "f6g7h8i9j0"]);
    expect(api.readLinkTitle).toHaveBeenCalledTimes(2);
  });

  it("keeps the name when the doctype shows no titles in links", async () => {
    const host = await mount(["Billing"], { field: { ...OWNER, options: "HD Team" } });
    expect(host.querySelector("button")!.textContent).toContain("Billing");
  });

  it("labels a value named like an object property by its name", async () => {
    const host = await mount(["constructor"], { field: { ...OWNER, fieldname: "name", value: "name" } });
    expect(host.querySelector("button")!.textContent).toContain("constructor");
  });

  it("reads nothing for an extra option or a field labelled by ID", async () => {
    await mount(["@me"], { extraOptions: [{ label: "@me", value: "@me" }] });
    await mount(["a1b2c3d4e5"], { field: { ...OWNER, fieldname: "name", value: "name" } });
    expect(api.readLinkTitle).not.toHaveBeenCalled();
  });

  it("shares the page's title reads with a single Link value", async () => {
    const single = useLinkTitle("User", "a1b2c3d4e5", true);
    const host = await mount(["a1b2c3d4e5"]);
    expect(single.value).toBe("Ann Lee");
    expect(host.querySelector("button")!.textContent).toContain("Ann Lee");
    expect(api.readLinkTitle).toHaveBeenCalledTimes(1);
  });
});
