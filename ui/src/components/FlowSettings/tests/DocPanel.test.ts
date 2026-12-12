import { afterEach, expect, it, vi } from "vitest";
import { createApp, h, reactive } from "vue";
import type { App } from "vue";
import DocPanel from "../DocPanel.vue";
import { FLOW_SETTINGS_HOST, call, type FlowBoot, type FlowSettingsHost } from "../host";
import type { FlowDoc, Spec } from "../specs";

vi.mock("../host", async (original) => ({
  ...(await original<typeof import("../host")>()),
  call: vi.fn(),
}));

const spec: Spec = {
  key: "things",
  doctype: "Thing",
  label: "Things",
  singular: "thing",
  titleField: "title",
  listFields: ["title"],
  fields: [{ name: "title", label: "Title", type: "text" }],
};

// past the search's 300ms debounce
const settle = (ms = 0) => new Promise((resolve) => setTimeout(resolve, ms));
let app: App | null = null;
let root: HTMLElement;

async function mount(rows: FlowDoc[], rights = ["read", "write", "create"]) {
  vi.mocked(call).mockImplementation(async (_method, args) => {
    const query = (args as { or_filters?: string[][] }).or_filters?.[0]?.[2]?.slice(1, -1);
    return query ? rows.filter((row) => String(row.title).includes(query)) : rows;
  });
  root = document.createElement("div");
  document.body.append(root);
  app = createApp({ render: () => h(DocPanel, { spec, icon: "lucide-bot" }) });
  const host: FlowSettingsHost = {
    can: (_, ptype) => rights.includes(ptype),
    state: reactive<{ boot: FlowBoot }>({ boot: {} }),
    changed: () => {},
    renamed: () => {},
    takeNewRecord: () => false,
  };
  app.provide(FLOW_SETTINGS_HOST, host);
  app.mount(root);
  await settle();
}

const things = (count: number) =>
  Array.from({ length: count }, (_, i) => ({
    name: `t${i}`,
    title: `Thing ${i}`,
  }));
const search = () => root.querySelector<HTMLInputElement>("input[placeholder=Search]");
const clear = () => root.querySelector<HTMLButtonElement>("[aria-label='Clear search']");

afterEach(() => {
  app?.unmount();
  app = null;
  root.remove();
});

it("shows the empty state with the list's icon, and no search", async () => {
  await mount([]);
  expect(search()).toBeNull();
  expect(root.querySelector(".lucide-bot")).toBeTruthy();
  expect(root.textContent).toContain("No things found");
  expect(root.textContent).toContain("Add one to get started.");
});

it("leaves out the hint to add one for a user who can't create", async () => {
  await mount([], ["read"]);
  expect(root.textContent).toContain("No things found");
  expect(root.textContent).not.toContain("Add one to get started.");
});

it("shows no search for 9 rows", async () => {
  await mount(things(9));
  expect(root.querySelectorAll("li")).toHaveLength(9);
  expect(search()).toBeNull();
});

it("searches a list of 10 rows, says when nothing matches, and clears with its x", async () => {
  await mount(things(10));
  expect(search()).toBeTruthy();
  expect(clear()).toBeNull();
  search()!.value = "zz";
  search()!.dispatchEvent(new Event("input"));
  await settle(400);
  expect(root.querySelectorAll("li")).toHaveLength(0);
  expect(root.textContent).toContain("No things found");
  expect(root.textContent).toContain("Try a different search.");
  // a typed search keeps the box, though the list is now short
  expect(search()).toBeTruthy();
  clear()!.click();
  await settle(400);
  expect(search()!.value).toBe("");
  // the x unmounts on a clear, so the search takes the focus back
  expect(document.activeElement).toBe(search());
  expect(root.querySelectorAll("li")).toHaveLength(10);
});
