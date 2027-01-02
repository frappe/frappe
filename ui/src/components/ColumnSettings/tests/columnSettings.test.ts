// The Columns popover as a switch list: Shown / Hidden, switches, rename, search, reset.
import { afterEach, describe, expect, it, vi } from "vitest";
import { createApp, h, nextTick, ref, type App } from "vue";

vi.mock("../../../composables/useDoctypeMeta", async () => {
  const { computed } = await import("vue");
  return {
    useDoctypeMeta: () => ({
      meta: computed(() => ({
        name: "Deal",
        fields: [
          { fieldname: "status", fieldtype: "Select", label: "Status" },
          {
            fieldname: "organization",
            fieldtype: "Link",
            label: "Organization",
          },
          {
            fieldname: "deal_value",
            fieldtype: "Currency",
            label: "Deal Value",
          },
          {
            fieldname: "close_date",
            fieldtype: "Date",
            label: "Expected Closure Date",
          },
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

async function mount(columns: Column[], props: Record<string, unknown> = {}) {
  const settings = ref<{ open: () => void } | null>(null);
  const model = ref(columns);
  const resets = ref(0);
  const root = document.createElement("div");
  document.body.appendChild(root);
  app = createApp({
    render: () =>
      h(ColumnSettings, {
        ref: settings,
        doctype: "Deal",
        modelValue: model.value,
        "onUpdate:modelValue": (value: Column[]) => (model.value = value),
        onReset: () => resets.value++,
        ...props,
      }),
  });
  app.mount(root);
  await settle();
  settings.value!.open();
  await settle();
  return { model, resets };
}

async function settle() {
  for (let i = 0; i < 4; i++) {
    await Promise.resolve();
    await nextTick();
  }
  await new Promise((resolve) => setTimeout(resolve, 0));
}

const labels = (slot: string) =>
  [...document.querySelectorAll<HTMLElement>(`[data-slot="${slot}"]`)]
    .filter((row) => row.style.display !== "none")
    .map((row) => row.querySelector("span")?.textContent?.trim());

function byLabel(label: string): HTMLElement {
  const found = document.querySelector<HTMLElement>(`[aria-label="${label}"]`);
  if (!found) throw new Error(`nothing labelled "${label}"`);
  return found;
}

function button(label: string): HTMLElement {
  const found = [...document.querySelectorAll<HTMLElement>("button")].find(
    (b) => b.textContent?.trim() === label
  );
  if (!found) throw new Error(`no button "${label}"`);
  return found;
}

async function search(query: string) {
  const input = document.querySelector<HTMLInputElement>(
    'input[placeholder="Search fields"]'
  )!;
  input.value = query;
  input.dispatchEvent(new Event("input"));
  await settle();
}

const shown: Column[] = [
  { fieldname: "status", label: "Status" },
  { fieldname: "deal_value", label: "Deal Value", width: "120px" },
];

describe("ColumnSettings", () => {
  it("lists the shown columns in table order and every other field A–Z", async () => {
    await mount(shown);
    expect(labels("shown-column")).toEqual(["Status", "Deal Value"]);
    expect(labels("hidden-column")).toEqual([
      "Created On",
      "Expected Closure Date",
      "Last Modified",
      "Modified By",
      "Name",
      "Organization",
      "Owner",
    ]);
  });

  it("hides a column with its switch and keeps the others' widths", async () => {
    const { model } = await mount(shown);
    byLabel("Hide Status").click();
    await settle();
    expect(model.value).toEqual([
      { fieldname: "deal_value", label: "Deal Value", width: "120px" },
    ]);
    expect(labels("hidden-column")).toContain("Status");
  });

  it("shows a hidden field by appending it", async () => {
    const { model } = await mount(shown);
    byLabel("Show Organization").click();
    await settle();
    expect(model.value.map((c) => c.fieldname)).toEqual([
      "status",
      "deal_value",
      "organization",
    ]);
    expect(labels("shown-column")).toEqual([
      "Status",
      "Deal Value",
      "Organization",
    ]);
  });

  it("filters both groups by the search", async () => {
    await mount(shown);
    await search("dat");
    expect(labels("shown-column")).toEqual([]);
    expect(document.body.textContent).toContain("No shown column matches");
    expect(labels("hidden-column")).toEqual(["Expected Closure Date"]);
    await search("STAT");
    expect(labels("shown-column")).toEqual(["Status"]);
    expect(document.body.textContent).toContain("No hidden field matches");
  });

  it("renames a column with the pencil", async () => {
    const { model } = await mount(shown);
    byLabel("Rename Status").click();
    await settle();
    const input = byLabel("Column label") as HTMLInputElement;
    expect(document.activeElement).toBe(input);
    expect([input.selectionStart, input.selectionEnd]).toEqual([0, 6]);
    input.value = "Stage";
    input.dispatchEvent(new Event("input"));
    input.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter" }));
    await settle();
    expect(model.value[0]).toEqual({ fieldname: "status", label: "Stage" });
  });

  it("renames on double-click and drops the edit on Escape", async () => {
    const { model } = await mount(shown);
    const name = document.querySelector<HTMLElement>(
      '[data-slot="shown-column"] span'
    )!;
    name.dispatchEvent(new MouseEvent("dblclick", { bubbles: true }));
    await settle();
    const input = byLabel("Column label") as HTMLInputElement;
    input.value = "Stage";
    input.dispatchEvent(new Event("input"));
    input.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape" }));
    await settle();
    expect(model.value[0].label).toBe("Status");
    expect(document.querySelector('[aria-label="Column label"]')).toBeNull();
  });

  it("shows Reset to default only when the host allows it, and confirms before it emits", async () => {
    await mount(shown);
    expect(document.body.textContent).not.toContain("Reset to default");
    app?.unmount();
    document.body.innerHTML = "";
    const { resets } = await mount(shown, { canReset: true });
    button("Reset to default").click();
    await settle();
    expect(resets.value).toBe(0);
    button("Confirm reset").click();
    await settle();
    expect(resets.value).toBe(1);
  });

  it("offers a host's synthetic column under Hidden", async () => {
    await mount(shown, {
      synthetic: [{ key: "_indicator", label: "Indicator" }],
    });
    expect(labels("hidden-column")).toContain("Indicator");
  });
});
