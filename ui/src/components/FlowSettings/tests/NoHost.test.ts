import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { App, Ref } from "vue";

// no page provides a host here, as in an app's own settings
const { call, toastError } = vi.hoisted(() => ({
  call: vi.fn(),
  toastError: vi.fn(),
}));
vi.mock("frappe-ui", async (original) => {
  const ui = await original<typeof import("frappe-ui")>();
  return { ...ui, frappeRequest: ({ url, params }: { url: string; params: object }) => call(url, params), toast: { ...ui.toast, error: toastError } };
});
// the icon set is an optional peer the test build does not resolve
vi.mock("../ProviderIcon.vue", () => ({ default: { render: () => null } }));

const BOOT = {
  permissions: {},
  user: {
    name: "ann@example.com",
    full_name: "Ann Lee",
    email: "ann@example.com",
  },
  prefs: { separateToolCalls: false },
};
const settle = () => new Promise((resolve) => setTimeout(resolve));

let apps: App[] = [];
let roots: HTMLElement[] = [];

// the host keeps one boot for the page, so each test loads the modules afresh, which is slow
vi.setConfig({ testTimeout: 30_000 });
beforeEach(() => {
  vi.resetModules();
  call.mockReset();
  toastError.mockReset();
});

afterEach(() => {
  apps.forEach((app) => app.unmount());
  roots.forEach((root) => root.remove());
  apps = [];
  roots = [];
});

async function mount(
  load: () => Promise<{ default: object }>,
  props: Record<string, unknown> = {},
  provide: (app: App) => void = () => {},
) {
  const { createApp, h } = await import("vue");
  const component = (await load()).default;
  const root = document.createElement("div");
  document.body.append(root);
  const app = createApp({ render: () => h(component, props) });
  provide(app);
  app.mount(root);
  apps.push(app);
  roots.push(root);
  await settle();
  return root;
}

const button = (root: HTMLElement, label: string) =>
  [...root.querySelectorAll("button")].find(
    (b) => b.textContent?.trim() === label,
  );

function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (error: unknown) => void;
  const promise = new Promise<T>((yes, no) => ((resolve = yes), (reject = no)));
  return { promise, resolve, reject };
}

it("loads boot once for two panels, shows its error, and Retry updates both", async () => {
  const first = deferred<typeof BOOT>();
  call.mockReturnValueOnce(first.promise);
  const panel = () => import("../FlowSettingsPanel.vue");
  const a = await mount(panel, { panel: "general" });
  const b = await mount(panel, { panel: "general" });
  expect(call).toHaveBeenCalledOnce();
  expect(call).toHaveBeenCalledWith("frappe.flow.api.api.boot", {});
  expect(a.textContent).toContain("Loading…");
  expect(b.textContent).toContain("Loading…");

  first.reject({ messages: ["Flow is <b>off</b>"] });
  await settle();
  for (const root of [a, b]) {
    expect(root.textContent).toContain("Could not load the settings");
    expect(root.textContent).toContain("Flow is off");
    expect(root.textContent).not.toContain("Signed in as");
  }

  call.mockResolvedValueOnce(BOOT);
  button(a, "Retry")!.click();
  await settle();
  expect(call).toHaveBeenCalledTimes(2);
  for (const root of [a, b]) {
    expect(root.textContent).not.toContain("Could not load the settings");
    expect(root.textContent).toContain("Show each step separately");
  }
});

it("hides Theme and who is signed in, and saves the steps switch through set_prefs, with a toast on failure", async () => {
  call.mockResolvedValueOnce(BOOT);
  const root = await mount(() => import("../GeneralPanel.vue"));
  expect(root.textContent).toContain("Your preferences.");
  expect(root.textContent).not.toContain("Ann Lee");
  expect(root.textContent).not.toContain("Theme");

  const toggle = root.querySelector<HTMLElement>("[role=switch]")!;
  expect(toggle.getAttribute("aria-checked")).toBe("false");
  call.mockResolvedValueOnce({ separateToolCalls: true });
  toggle.click();
  await settle();
  expect(call).toHaveBeenLastCalledWith("frappe.flow.api.api.set_prefs", {
    prefs: { separateToolCalls: true },
  });
  expect(toggle.getAttribute("aria-checked")).toBe("true");

  call.mockRejectedValueOnce({ messages: ["Not permitted"] });
  toggle.click();
  await settle();
  expect(toastError).toHaveBeenCalledWith("Not permitted");
  expect(toggle.getAttribute("aria-checked")).toBe("true");
});

it("reports a typed key as unsaved until it connects or goes back", async () => {
  call.mockImplementation(async (method: string) =>
    method === "frappe.flow.api.setup.connect" ? { ok: true, message: "" } : {},
  );
  const { FLOW_SETTINGS_DIRTY } = await import("../host");
  let dirty: Ref<boolean> | null = null;
  const root = await mount(
    () => import("../ConnectSetup.vue"),
    { list: true },
    (app) => app.provide(FLOW_SETTINGS_DIRTY, (form) => (dirty = form)),
  );
  const type = async (value: string) => {
    const input = root.querySelector<HTMLInputElement>("input[type=password]")!;
    input.value = value;
    input.dispatchEvent(new Event("input"));
    await settle();
  };
  const open = async () => {
    root.querySelector<HTMLButtonElement>("button:not(:disabled)")!.click();
    await settle();
  };

  expect(dirty!.value).toBe(false);
  await open();
  await type("my-key");
  expect(dirty!.value).toBe(true);

  button(root, "Back")!.click();
  await settle();
  expect(dirty!.value).toBe(false);

  await open();
  await type("my-key");
  expect(dirty!.value).toBe(true);
  root.querySelector("form")!.dispatchEvent(new Event("submit"));
  await settle();
  expect(call).toHaveBeenCalledWith("frappe.flow.api.setup.connect", {
    provider: "anthropic",
    api_key: "my-key",
    base_url: undefined,
  });
  expect(dirty!.value).toBe(false);
});

it("loads boot again when a Flow Tool changes, keeping its rows in view, and not for a skill", async () => {
  const boot = {
    ...BOOT,
    permissions: {
      "Flow Tool": ["read", "write"],
      "Flow Skill": ["read", "write"],
    },
    unavailable_tools: [] as string[],
  };
  const second = deferred<typeof boot>();
  call.mockImplementation((method: string, args: { doctype?: string }) => {
    if (method === "frappe.flow.api.api.boot")
      return call.mock.calls.filter(([m]) => m === method).length === 1
        ? Promise.resolve(boot)
        : second.promise;
    if (method === "frappe.client.get_list")
      return Promise.resolve(
        args.doctype === "Flow Tool"
          ? [
              {
                name: "run_report",
                title: "Run report",
                type: "Script",
                enabled: 0,
              },
            ]
          : [{ name: "triage", title: "Triage", description: "", enabled: 0 }],
      );
    return Promise.resolve({});
  });
  const bootCalls = () =>
    call.mock.calls.filter(([method]) => method === "frappe.flow.api.api.boot")
      .length;
  const panel = () => import("../FlowSettingsPanel.vue");

  const skills = await mount(panel, { panel: "skills" });
  expect(skills.textContent).toContain("Triage");
  skills.querySelector<HTMLElement>("[role=switch]")!.click();
  await settle();
  expect(call).toHaveBeenCalledWith(
    "frappe.client.set_value",
    expect.objectContaining({
      doctype: "Flow Skill",
    }),
  );
  expect(bootCalls()).toBe(1);

  const tools = await mount(panel, { panel: "tools" });
  expect(tools.textContent).toContain("Run report");
  expect(tools.textContent).not.toContain("Unavailable");
  tools.querySelector<HTMLElement>("[role=switch]")!.click();
  await settle();
  expect(bootCalls()).toBe(2);
  expect(tools.textContent).not.toContain("Loading…");
  expect(tools.textContent).toContain("Run report");

  second.resolve({ ...boot, unavailable_tools: ["run_report"] });
  await settle();
  expect(tools.textContent).toContain("Unavailable");
});

it("keeps the newest boot when two reloads answer out of order", async () => {
  const answers = [deferred<object>(), deferred<object>(), deferred<object>()];
  call.mockImplementation(() => answers[call.mock.calls.length - 1].promise);
  const { useFlowSettingsHost } = await import("../host");
  const host = useFlowSettingsHost();
  answers[0].resolve(BOOT);
  await settle();

  // removing a provider reports its models changed at once
  host.changed("Flow Provider");
  host.changed("Flow Model");
  expect(call).toHaveBeenCalledTimes(3);
  answers[2].resolve({ ...BOOT, unavailable_tools: ["newest"] });
  await settle();
  answers[1].resolve({ ...BOOT, unavailable_tools: ["older"] });
  await settle();
  expect(host.state.boot.unavailable_tools).toEqual(["newest"]);
  expect(host.state.loading).toBe(false);
});

it("keeps the rows in view and shows a toast when a reload after a save fails", async () => {
  const boot = {
    ...BOOT,
    permissions: { "Flow Tool": ["read", "write"] },
    unavailable_tools: [] as string[],
  };
  let boots = 0;
  call.mockImplementation((method: string) => {
    if (method === "frappe.flow.api.api.boot")
      return ++boots === 1
        ? Promise.resolve(boot)
        : Promise.reject({ messages: ["Server busy"] });
    if (method === "frappe.client.get_list")
      return Promise.resolve([
        { name: "run_report", title: "Run report", type: "Script", enabled: 0 },
      ]);
    return Promise.resolve({});
  });
  const tools = await mount(() => import("../FlowSettingsPanel.vue"), {
    panel: "tools",
  });
  expect(tools.textContent).toContain("Run report");
  tools.querySelector<HTMLElement>("[role=switch]")!.click();
  await settle();
  await settle();
  expect(boots).toBe(2);
  expect(toastError).toHaveBeenCalledWith("Server busy");
  expect(tools.textContent).not.toContain("Could not load the settings");
  expect(tools.textContent).toContain("Run report");
});
