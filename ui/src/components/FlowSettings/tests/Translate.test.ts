import { afterAll, expect, it, vi } from "vitest";
import { createApp, h, reactive, ref } from "vue";
import FlowSettingsPanel from "../FlowSettingsPanel.vue";
import {
  FLOW_SETTINGS_HOST,
  type FlowBoot,
  type FlowSettingsHost,
} from "../host";
import { serviceFor } from "../services";

// lists and records load empty
const { call } = vi.hoisted(() => ({
  call: vi.fn(async (method: string) =>
    method === "frappe.client.get" ? {} : [],
  ),
}));
vi.mock("frappe-ui", async (original) => ({
  ...(await original<typeof import("frappe-ui")>()),
  frappeRequest: ({ url, params }: { url: string; params: object }) => call(url, params),
}));
vi.mock("../ProviderIcon.vue", () => ({ default: { render: () => null } }));

// as Helpdesk's: its messages arrive after this page's modules load, in a ref
const messages = ref<Record<string, string>>({});
const global = globalThis as {
  __?: (message: string, args?: unknown[]) => string;
};
global.__ = (message, args = []) =>
  (messages.value[message] ?? message).replace(/\{(\d+)\}/g, (match, i) =>
    String(args[Number(i)] ?? match),
  );
afterAll(() => delete global.__);

const settle = () => new Promise((resolve) => setTimeout(resolve));

function mount(panel: "agents" | "general") {
  const root = document.createElement("div");
  document.body.append(root);
  const app = createApp({ render: () => h(FlowSettingsPanel, { panel }) });
  // not owning the window, General leaves the page theme (and jsdom's missing matchMedia) alone
  const host: FlowSettingsHost = {
    ownsWindow: false,
    can: () => true,
    state: reactive<{ boot: FlowBoot }>({
      boot: {
        permissions: {},
        user: { name: "ann@example.com", full_name: "Ann Lee" },
      },
    }),
    changed: () => {},
    renamed: () => {},
    takeNewRecord: () => false,
  };
  app.provide(FLOW_SETTINGS_HOST, host);
  app.mount(root);
  return root;
}

it("shows a list heading and a field label in messages that arrive after the specs load", async () => {
  const list = mount("agents");
  const form = mount("general");
  await settle();
  expect(list.querySelector("h2")?.textContent?.trim()).toBe("Agents");
  expect(form.textContent).toContain("Helper model");

  messages.value = { Agents: "Agenten", "Helper model": "Hilfsmodell" };
  await settle();
  expect(list.querySelector("h2")?.textContent?.trim()).toBe("Agenten");
  expect(form.textContent).toContain("Hilfsmodell");
  expect(form.textContent).not.toContain("Helper model");
});

it("names a provider's console in the messages of the moment it is read", () => {
  expect(serviceFor("openrouter")?.console).toBe("OpenRouter console");
  messages.value = { "{0} console": "{0}-Konsole" };
  expect(serviceFor("openrouter")?.console).toBe("OpenRouter-Konsole");
  expect(serviceFor("anthropic")?.console).toBe("Anthropic Console");
});
