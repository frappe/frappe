import { afterEach, expect, it, vi } from "vitest";
import { createApp, h, nextTick, ref } from "vue";
import type { App, Ref } from "vue";
import FlowSettingsPanel from "../FlowSettingsPanel.vue";
import { edits } from "./stubPanel";

// each panel is a stand-in that reports the edits the test makes
vi.mock("../DocPanel.vue", async () => ({ default: (await import("./stubPanel")).stub("doc") }));
vi.mock("../GeneralPanel.vue", async () => ({ default: (await import("./stubPanel")).stub("general") }));
vi.mock("../ModelsPanel.vue", async () => ({ default: (await import("./stubPanel")).stub("models") }));
vi.mock("../KnowledgePanel.vue", async () => ({ default: (await import("./stubPanel")).stub("knowledge") }));

let app: App | null = null;
let root: HTMLElement;

function mount(props: () => Record<string, unknown>) {
  root = document.createElement("div");
  document.body.append(root);
  app = createApp({ render: () => h(FlowSettingsPanel, props()) });
  app.mount(root);
}

afterEach(() => {
  app?.unmount();
  app = null;
  root.remove();
  edits.value = false;
});

it("draws the panel it is given, under the title given", () => {
  mount(() => ({ panel: "skills", title: "Playbooks" }));
  expect(root.querySelector("[data-panel=doc]")?.textContent).toBe("Playbooks");
});

it("draws a record panel under its own label with no title", () => {
  mount(() => ({ panel: "skills" }));
  expect(root.textContent).toBe("Skills");
});

it("draws nothing yet for advanced", () => {
  mount(() => ({ panel: "advanced" }));
  expect(root.querySelector("section")).toBeNull();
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
