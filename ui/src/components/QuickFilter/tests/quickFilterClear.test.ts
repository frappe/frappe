import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createApp, h, nextTick, ref } from "vue";
import type { App } from "vue";

vi.mock("../../../composables/useDoctypeMeta", async () => {
  const { ref } = await import("vue");
  return {
    useDoctypeMeta: () => ({ meta: ref({ name: "ToDo", fields: [] }) }),
  };
});

import QuickFilter from "../QuickFilter.vue";
import type { Filter, FilterField } from "../../Filter/types";

const SUBJECT: FilterField = {
  label: "Subject",
  value: "subject",
  fieldname: "subject",
  fieldtype: "Data",
};

const filters = ref<Filter[]>([]);
let app: App;

beforeEach(() => {
  vi.useFakeTimers();
  filters.value = [];
});

afterEach(() => {
  app.unmount();
  document.body.innerHTML = "";
  vi.useRealTimers();
});

async function mount() {
  const host = document.createElement("div");
  document.body.appendChild(host);
  app = createApp({
    render: () =>
      h(QuickFilter, {
        doctype: "ToDo",
        fields: [SUBJECT],
        filters: filters.value,
        "onUpdate:filters": (value: Filter[]) => (filters.value = value),
      }),
  });
  app.mount(host);
  await nextTick();
  return host.querySelector<HTMLInputElement>("input")!;
}

async function type(input: HTMLInputElement, value: string) {
  input.value = value;
  input.dispatchEvent(new Event("input", { bubbles: true }));
  await vi.runAllTimersAsync();
}

describe("QuickFilter text input", () => {
  it("stays cleared when the click that clears it also takes its focus", async () => {
    const input = await mount();
    await type(input, "late order");
    expect(filters.value).toMatchObject([{ value: "late order" }]);

    input.dispatchEvent(new Event("change", { bubbles: true }));
    filters.value = [];
    await vi.runAllTimersAsync();

    expect(filters.value).toEqual([]);
    expect(input.value).toBe("");
  });

  it("still filters by the next text typed", async () => {
    const input = await mount();
    await type(input, "late");
    await type(input, "late order");
    expect(filters.value).toMatchObject([{ value: "late order" }]);
  });
});
