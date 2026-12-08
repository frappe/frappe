import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createApp, h, nextTick } from "vue";
import type { App } from "vue";

const api = vi.hoisted(() => ({ searchLinks: vi.fn() }));
vi.mock("../searchLinks", () => ({ searchLinks: api.searchLinks }));

import Link from "../Link.vue";

const apps: App[] = [];

beforeEach(() => {
  api.searchLinks.mockReset();
  api.searchLinks.mockResolvedValue([]);
});

afterEach(() => {
  for (const app of apps.splice(0)) app.unmount();
  document.body.innerHTML = "";
});

async function openLink(props: Record<string, unknown>) {
  const host = document.createElement("div");
  document.body.appendChild(host);
  const app = createApp({
    render: () => h(Link, { doctype: "DocType", filters: { istable: 0 }, open: true, ...props }),
  });
  app.mount(host);
  apps.push(app);
  await nextTick();
}

describe("link search", () => {
  it("searches with the given query", async () => {
    await openLink({ query: "app.api.doctypes" });
    expect(api.searchLinks).toHaveBeenLastCalledWith("DocType", {
      txt: "",
      filters: { istable: 0 },
      limit: undefined,
      query: "app.api.doctypes",
    });
  });

  it("uses the doctype's own search without a query", async () => {
    await openLink({});
    expect(api.searchLinks.mock.lastCall?.[1].query).toBeUndefined();
  });
});
