// The Sort popover: a sentence per sort, the field picker, direction words, add, remove, reset.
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

import SortBy from "../SortBy.vue";
import type { Sort } from "../types";

let app: App | undefined;

afterEach(() => {
  app?.unmount();
  app = undefined;
  document.body.innerHTML = "";
});

async function mount(sorts: Sort[]) {
  const control = ref<{ open: () => void } | null>(null);
  const model = ref(sorts);
  const root = document.createElement("div");
  document.body.appendChild(root);
  app = createApp({
    render: () =>
      h(SortBy, {
        ref: control,
        doctype: "Deal",
        modelValue: model.value,
        "onUpdate:modelValue": (value: Sort[]) => (model.value = value),
      }),
  });
  app.mount(root);
  await settle();
  return { control: control.value!, model };
}

async function settle() {
  for (let i = 0; i < 4; i++) {
    await Promise.resolve();
    await nextTick();
  }
  await new Promise((resolve) => setTimeout(resolve, 0));
}

const text = () => document.body.textContent ?? "";

function button(label: string): HTMLElement {
  const found = [...document.querySelectorAll<HTMLElement>("button")].find(
    (b) =>
      b.textContent?.trim() === label || b.getAttribute("aria-label") === label
  );
  if (!found) throw new Error(`no button "${label}"`);
  return found;
}

function option(label: string): HTMLElement {
  const found = [
    ...document.querySelectorAll<HTMLElement>('[role="option"]'),
  ].find((o) => o.textContent?.trim() === label);
  if (!found) throw new Error(`no option "${label}"`);
  return found;
}

async function pick(label: string) {
  option(label).click();
  await settle();
}

describe("SortBy", () => {
  it("opens the field picker from open() while nothing is sorted", async () => {
    const { control } = await mount([]);
    expect(text()).not.toContain("Deal Value");
    control.open();
    await settle();
    expect(
      document.querySelector('input[placeholder="Search fields"]')
    ).not.toBeNull();
    expect(text()).toContain("Deal Value");
  });

  it("sorts by the first picked field, with its type's default direction", async () => {
    const { control, model } = await mount([]);
    control.open();
    await settle();
    await pick("Deal Value");
    expect(model.value).toEqual([
      { fieldname: "deal_value", direction: "desc" },
    ]);
    // the sort popover takes over, so the direction is one click away
    expect(text()).toContain("Highest first");
    expect(text()).toContain("Add another sort");
  });

  it("reads each sort as a sentence with the field type's direction words", async () => {
    const { control } = await mount([
      { fieldname: "close_date", direction: "desc" },
      { fieldname: "status", direction: "asc" },
      { fieldname: "deal_value", direction: "asc" },
    ]);
    control.open();
    await settle();
    const rows = [...document.querySelectorAll('[data-slot="sort-row"]')].map(
      (r) => r.textContent?.replace(/\s+/g, " ").trim()
    );
    expect(rows[0]).toContain("Sort by");
    expect(rows[0]).toContain("Expected Closure Date");
    expect(rows[0]).toContain("Newest first");
    expect(rows[1]).toContain("then by");
    expect(rows[1]).toContain("A → Z");
    expect(rows[2]).toContain("Lowest first");
  });

  it("adds a row whose field input is focused with its list open", async () => {
    const { control, model } = await mount([
      { fieldname: "status", direction: "asc" },
    ]);
    control.open();
    await settle();
    button("Add another sort").click();
    await settle();
    const input = document.querySelector<HTMLInputElement>(
      '[data-slot="new-sort-row"] input'
    )!;
    expect(document.activeElement).toBe(input);
    expect(document.querySelector('[role="option"]')).not.toBeNull();
    expect(() => option("Status")).toThrow();
    await pick("Expected Closure Date");
    expect(model.value).toEqual([
      { fieldname: "status", direction: "asc" },
      { fieldname: "close_date", direction: "desc" },
    ]);
    expect(document.querySelector('[data-slot="new-sort-row"]')).toBeNull();
  });

  it("drops the new row when its list closes with no field picked", async () => {
    const { control, model } = await mount([
      { fieldname: "status", direction: "asc" },
    ]);
    control.open();
    await settle();
    button("Add another sort").click();
    await settle();
    const input = document.querySelector<HTMLInputElement>(
      '[data-slot="new-sort-row"] input'
    )!;
    input.dispatchEvent(
      new KeyboardEvent("keydown", { key: "Escape", bubbles: true })
    );
    await settle();
    expect(document.querySelector('[data-slot="new-sort-row"]')).toBeNull();
    expect(model.value).toEqual([{ fieldname: "status", direction: "asc" }]);
  });

  it("changes a row's field in place, like a Link field", async () => {
    const { control, model } = await mount([
      { fieldname: "status", direction: "asc" },
    ]);
    control.open();
    await settle();
    const input = document.querySelector<HTMLInputElement>(
      '[data-slot="sort-row"] input'
    )!;
    expect(input.value).toBe("Status");
    expect(document.querySelector('input[placeholder="Search fields"]')).toBe(
      null
    );
    input.click();
    await settle();
    expect(option("Status").getAttribute("data-state")).toBe("checked");
    await pick("Deal Value");
    expect(model.value).toEqual([
      { fieldname: "deal_value", direction: "desc" },
    ]);
  });

  it("removes a sort and resets all of them", async () => {
    const { control, model } = await mount([
      { fieldname: "status", direction: "asc" },
      { fieldname: "deal_value", direction: "desc" },
    ]);
    control.open();
    await settle();
    button("Remove sort").click();
    await settle();
    expect(model.value).toEqual([
      { fieldname: "deal_value", direction: "desc" },
    ]);
    button("Reset").click();
    await settle();
    expect(model.value).toEqual([]);
  });

  it("keeps the Sort trigger's last button as the one that opens the popover", async () => {
    await mount([{ fieldname: "status", direction: "asc" }]);
    const buttons = document.querySelectorAll("button");
    buttons[buttons.length - 1].click();
    await settle();
    expect(text()).toContain("Add another sort");
  });
});
