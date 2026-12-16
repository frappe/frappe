import { afterEach, expect, it } from "vitest";
import { createApp, h, nextTick, ref } from "vue";
import type { App } from "vue";
import { FLOW_SETTINGS_TABS } from "../host";
import SettingsPage from "../SettingsPage.vue";

let app: App | null = null;
let root: HTMLElement;

afterEach(() => {
  app?.unmount();
  app = null;
  root.remove();
});

function mount(on: boolean) {
  const back = ref("");
  const tabs = { on: ref(on), record: ref(false), actions: ref(null), description: ref("") };
  root = document.createElement("div");
  document.body.append(root);
  app = createApp({
    render: () =>
      h(SettingsPage, {
        title: back.value ? "Write a reply" : "Skills",
        description: "What agents can do.",
        back: back.value,
      }),
  });
  app.provide(FLOW_SETTINGS_TABS, tabs);
  app.mount(root);
  const headings = () => [...root.querySelectorAll("h2")].map((el) => el.textContent);
  return { back, tabs, headings };
}

it("draws the title as a heading, with the description under it", () => {
  const { headings, tabs } = mount(false);
  expect(headings()).toEqual(["Skills"]);
  expect(root.textContent).toContain("What agents can do.");
  expect(tabs.record.value).toBe(false);
});

it("under the Advanced tabs moves a list's description to the tabs' heading, and a record's page hides the tabs", async () => {
  const { back, headings, tabs } = mount(true);
  expect(headings()).toEqual([]);
  expect(root.textContent).not.toContain("What agents can do.");
  expect(tabs.description.value).toBe("What agents can do.");
  expect(tabs.record.value).toBe(false);

  back.value = "Back to skills";
  await nextTick();
  expect(headings()).toEqual(["Write a reply"]);
  expect(tabs.record.value).toBe(true);

  app!.unmount();
  app = null;
  expect(tabs.record.value).toBe(false);
});
