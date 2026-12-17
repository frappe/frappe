import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { createApp, h, reactive, type App } from "vue";
import FlowSettingsPanel from "../FlowSettingsPanel.vue";
import {
  FLOW_SETTINGS_HOST,
  type FlowBoot,
  type FlowSettingsHost,
} from "../host";

const { call } = vi.hoisted(() => ({ call: vi.fn() }));
vi.mock("frappe-ui", async (original) => ({
  ...(await original<typeof import("frappe-ui")>()),
  frappeRequest: ({ url, params }: { url: string; params: object }) => call(url, params),
}));
// the icon set is an optional peer the test build does not resolve
vi.mock("../ProviderIcon.vue", () => ({ default: { render: () => null } }));

const settle = (ms = 0) => new Promise((resolve) => setTimeout(resolve, ms));
let app: App | null = null;
let root: HTMLElement;

beforeEach(() => call.mockReset().mockResolvedValue([]));
function unmount() {
  app?.unmount();
  root?.remove();
}
afterEach(unmount);

async function mount(props: InstanceType<typeof FlowSettingsPanel>["$props"]) {
  unmount();
  root = document.createElement("div");
  document.body.append(root);
  app = createApp({ render: () => h(FlowSettingsPanel, props) });
  app.provide(FLOW_SETTINGS_HOST, {
    can: () => true,
    state: reactive<{ boot: FlowBoot }>({ boot: { permissions: {} } }),
    changed: () => {},
    renamed: () => {},
    takeNewRecord: () => false,
  } satisfies FlowSettingsHost);
  app.mount(root);
  await settle();
}

const listed = (doctype: string) =>
  call.mock.calls.filter(
    ([method, args]) =>
      method === "frappe.client.get_list" && args.doctype === doctype,
  );
const lastList = (doctype: string) => listed(doctype).at(-1)?.[1];
const OWN = { app: ["in", ["helpdesk", ""]] };

it("lists an app's own agents and the site's, with the search on top", async () => {
  // the search shows once a list has 10 rows
  call.mockResolvedValue(
    Array.from({ length: 10 }, (_, i) => ({
      name: `a${i}`,
      title: `Agent ${i}`,
    })),
  );
  await mount({ panel: "agents", app: "helpdesk" });
  expect(lastList("Flow Agent")).toMatchObject({
    filters: OWN,
    or_filters: [],
  });
  expect(root.textContent).not.toContain("show in Flow");

  const search = root.querySelector<HTMLInputElement>(
    "input[placeholder=Search]",
  )!;
  search.value = "bot";
  search.dispatchEvent(new Event("input"));
  await settle(400); // the search waits 300 ms for typing to stop
  expect(lastList("Flow Agent")).toMatchObject({
    filters: OWN,
    or_filters: expect.arrayContaining([["title", "like", "%bot%"]]),
  });
});

it("lists every agent with no app, and every tool even with one", async () => {
  await mount({ panel: "agents" });
  expect(lastList("Flow Agent")?.filters).toEqual({});
  await mount({ panel: "tools", app: "helpdesk" });
  expect(lastList("Flow Tool")?.filters).toEqual({});
});

it("lists the agents of every app a host names, and the site's", async () => {
  await mount({ panel: "agents", app: ["helpdesk", "frappe"] });
  expect(lastList("Flow Agent")?.filters).toEqual({
    app: ["in", ["helpdesk", "frappe", ""]],
  });
});

it("passes the app to the skills and triggers tabs of advanced", async () => {
  await mount({ panel: "advanced", app: "helpdesk" });
  await settle();
  expect(lastList("Flow Skill")?.filters).toEqual(OWN);
  const triggers = [...root.querySelectorAll<HTMLElement>("[role=tab]")].find(
    (tab) => tab.textContent?.trim() === "Triggers",
  )!;
  triggers.dispatchEvent(new MouseEvent("mousedown", { bubbles: true }));
  triggers.click();
  await settle();
  expect(lastList("Flow Trigger")?.filters).toEqual(OWN);
});
