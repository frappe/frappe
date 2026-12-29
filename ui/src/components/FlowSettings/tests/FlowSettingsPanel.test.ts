import { afterEach, expect, it, vi } from "vitest";
import { createApp, h, nextTick, reactive, ref } from "vue";
import type { App, Ref } from "vue";
import { confirmDiscard } from "../../Settings/confirmDiscard";
import FlowSettingsPanel, { type FlowSettingsPanelName } from "../FlowSettingsPanel.vue";
import { FLOW_SETTINGS_HOST, type FlowBoot, type FlowSettingsHost } from "../host";
import { edits } from "./stubPanel";

// each panel is a stand-in that reports the edits the test makes
vi.mock("../DocPanel.vue", async () => ({ default: (await import("./stubPanel")).stub("doc") }));
vi.mock("../GeneralPanel.vue", async () => ({ default: (await import("./stubPanel")).stub("general") }));
vi.mock("../ModelsPanel.vue", async () => ({ default: (await import("./stubPanel")).stub("models") }));
vi.mock("../KnowledgePanel.vue", async () => ({ default: (await import("./stubPanel")).stub("knowledge") }));

vi.mock("../../Settings/confirmDiscard", () => ({ confirmDiscard: vi.fn() }));

// the tabs pick their first tab after their triggers render
const settle = () => new Promise((resolve) => setTimeout(resolve));

let app: App | null = null;
let root: HTMLElement;
let readable: (doctype: string) => boolean = () => true;
let loadBoot: (boot: FlowBoot) => void;

function mount(props: () => InstanceType<typeof FlowSettingsPanel>["$props"]) {
  root = document.createElement("div");
  document.body.append(root);
  app = createApp({ render: () => h(FlowSettingsPanel, props()) });
  const host: FlowSettingsHost = {
    can: (doctype) => readable(doctype),
    state: reactive<{ boot: FlowBoot }>({ boot: { permissions: {} } }),
    changed: () => {},
    renamed: () => {},
    takeNewRecord: () => false,
  };
  app.provide(FLOW_SETTINGS_HOST, host);
  loadBoot = (boot) => (host.state.boot = boot);
  app.mount(root);
}

afterEach(() => {
  app?.unmount();
  app = null;
  root.remove();
  edits.value = false;
  readable = () => true;
  vi.mocked(confirmDiscard).mockClear();
});

it("draws the panel it is given, under the title given", () => {
  mount(() => ({ panel: "skills", title: "Playbooks" }));
  expect(root.querySelector("[data-panel=doc]")?.textContent).toBe("Playbooks");
});

it("draws a record panel under its own label with no title", () => {
  mount(() => ({ panel: "skills" }));
  expect(root.textContent).toBe("Skills");
});

it("draws advanced as tabs of the panels the user can read, Chat preferences last", async () => {
  readable = (doctype) => doctype !== "Flow Tool";
  mount(() => ({ panel: "advanced" }));
  await settle();
  const tabs = [...root.querySelectorAll("[role=tab]")].map((tab) => tab.textContent?.trim());
  expect(tabs).toEqual(["Skills", "Triggers", "Memories", "Chat preferences"]);
  expect(root.querySelector("h2")?.textContent).toBe("Advanced");
  expect(root.querySelector("[data-panel=doc]")?.textContent).toBe("Skills");
});

it("draws no advanced tabs until the permissions load", async () => {
  mount(() => ({ panel: "advanced" }));
  loadBoot({});
  await settle();
  expect(root.querySelectorAll("[role=tab]")).toHaveLength(0);
  loadBoot({ permissions: {} });
  await settle();
  expect(root.querySelector("[role=tab][aria-selected=true]")?.textContent?.trim()).toBe("Skills");
});

it("asks before a tab with unsaved edits is left", async () => {
  mount(() => ({ panel: "advanced", title: "More" }));
  await settle();
  expect(root.querySelector("h2")?.textContent).toBe("More");
  const tab = (label: string) =>
    [...root.querySelectorAll<HTMLElement>("[role=tab]")].find(
      (el) => el.textContent?.trim() === label,
    )!;
  const open = async (label: string) => {
    tab(label).dispatchEvent(new MouseEvent("mousedown", { bubbles: true }));
    await settle();
  };

  await open("Chat preferences");
  expect(root.querySelector("[data-panel=general]")).not.toBeNull();

  edits.value = true;
  await settle();
  await open("Tools");
  expect(confirmDiscard).toHaveBeenCalledOnce();
  expect(root.querySelector("[data-panel=general]")).not.toBeNull();

  vi.mocked(confirmDiscard).mock.calls[0][1]();
  await settle();
  expect(root.querySelector("[data-panel=doc]")?.textContent).toBe("Tools");
});

it("reports a form's unsaved edits as dirty, and clean when it unmounts", async () => {
  const dirty: Ref<boolean> = ref(false);
  mount(() => ({
    panel: "models",
    dirty: dirty.value,
    "onUpdate:dirty": (value: boolean) => (dirty.value = value),
  }));
  await nextTick();
  expect(dirty.value).toBe(false);

  edits.value = true;
  await nextTick();
  expect(dirty.value).toBe(true);

  edits.value = false;
  await nextTick();
  expect(dirty.value).toBe(false);

  edits.value = true;
  await nextTick();
  app!.unmount();
  app = null;
  expect(dirty.value).toBe(false);
});

it("mounts a record panel again when the panel changes", async () => {
  const panel = ref<FlowSettingsPanelName>("agents");
  mount(() => ({ panel: panel.value }));
  const agents = root.querySelector("[data-panel=doc]");
  panel.value = "skills";
  await nextTick();
  const skills = root.querySelector("[data-panel=doc]");
  expect(skills?.textContent).toBe("Skills");
  expect(skills).not.toBe(agents);
});

it("puts an Unsaved badge after the Advanced heading while a tab's form has edits", async () => {
  mount(() => ({ panel: "advanced" }));
  await settle();
  const heading = root.querySelector("h2")!;
  expect(heading.textContent?.trim()).toBe("Advanced");
  expect(heading.nextElementSibling).toBeNull();
  edits.value = true;
  await nextTick();
  expect(heading.nextElementSibling?.textContent?.trim()).toBe("Unsaved");
});
