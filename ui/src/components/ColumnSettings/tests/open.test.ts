// `open()` opens what the Columns button opens, for a host's own command, such as a palette's.
import { afterEach, describe, expect, it, vi } from "vitest";
import { createApp, h, nextTick, ref, type App } from "vue";

vi.mock("../../../composables/useDoctypeMeta", async () => {
  const { computed } = await import("vue");
  return {
    useDoctypeMeta: () => ({
      meta: computed(() => ({
        name: "Lead",
        fields: [
          { fieldname: "status", fieldtype: "Select", label: "Status" },
          { fieldname: "notes", fieldtype: "Small Text", label: "Notes" },
        ],
      })),
    }),
  };
});

import ColumnSettings from "../ColumnSettings.vue";
import type { Column } from "../types";

let app: App | undefined;

afterEach(() => {
  app?.unmount();
  app = undefined;
  document.body.innerHTML = "";
});

async function mount(columns: Column[]) {
  const settings = ref<{ open: () => void } | null>(null);
  const model = ref(columns);
  const root = document.createElement("div");
  document.body.appendChild(root);
  app = createApp({
    render: () =>
      h(ColumnSettings, {
        ref: settings,
        doctype: "Lead",
        modelValue: model.value,
        "onUpdate:modelValue": (value: Column[]) => (model.value = value),
      }),
  });
  app.mount(root);
  await settle();
  return settings.value!;
}

async function settle() {
  for (let i = 0; i < 4; i++) {
    await Promise.resolve();
    await nextTick();
  }
  await new Promise((resolve) => setTimeout(resolve, 0));
}

const text = () => document.body.textContent ?? "";

describe("ColumnSettings open()", () => {
  it("opens the popover with the shown columns", async () => {
    const settings = await mount([{ fieldname: "status", label: "Status" }]);
    expect(text()).not.toContain("Shown");
    settings.open();
    await settle();
    expect(text()).toContain("Shown");
    expect(text()).toContain("Hidden");
  });

  it("opens the same popover while no column is shown, every field under Hidden", async () => {
    const settings = await mount([]);
    expect(text()).not.toContain("Notes");
    settings.open();
    await settle();
    expect(text()).toContain("No column shown");
    expect(text()).toContain("Notes");
  });
});
