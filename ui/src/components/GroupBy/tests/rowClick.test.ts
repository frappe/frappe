// A group row is clickable only when the host listens for `rowClick`.
import { afterEach, describe, expect, it, vi } from "vitest";
import { createApp, h, nextTick, type App } from "vue";

vi.mock("../../../composables/useDoctypeMeta", async () => {
  const { computed } = await import("vue");
  return {
    useDoctypeMeta: () => ({
      meta: computed(() => ({
        name: "Lead",
        fields: [{ fieldname: "status", fieldtype: "Select", label: "Status" }],
      })),
    }),
  };
});

import GroupByTable from "../GroupByTable.vue";
import type { GroupBySettings } from "../types";

const GROUP_BY: GroupBySettings = {
  fields: ["status"],
  aggregates: [{ function: "count" }],
  showTotals: true,
};
const ROWS = [
  { status: "Open", aggregate_0: 3 },
  { status: "Won", aggregate_0: 1 },
];

let app: App | undefined;

afterEach(() => {
  app?.unmount();
  app = undefined;
  document.body.innerHTML = "";
});

async function mount(listeners: Record<string, unknown> = {}) {
  const root = document.createElement("div");
  document.body.appendChild(root);
  app = createApp({
    render: () =>
      h(GroupByTable, {
        doctype: "Lead",
        groupBy: GROUP_BY,
        rows: ROWS,
        totals: { aggregate_0: 4 },
        ...listeners,
      }),
  });
  app.mount(root);
  await nextTick();
}

const rows = () => [
  ...document.querySelectorAll<HTMLElement>(
    "[data-slot=list-row]:not([data-slot=list-header] *)"
  ),
];
const rowOf = (text: string) => rows().find((row) => row.textContent?.includes(text))!;

describe("GroupByTable rowClick", () => {
  it("hands the clicked group's row to the host", async () => {
    const onRowClick = vi.fn();
    await mount({ onRowClick });
    rowOf("Won").click();
    expect(onRowClick).toHaveBeenCalledWith(ROWS[1]);
  });

  it("draws group rows as buttons, so Enter and Space click them", async () => {
    await mount({ onRowClick: vi.fn() });
    expect(rowOf("Open").tagName).toBe("BUTTON");
    expect(rowOf("Open").getAttribute("type")).toBe("button");
  });

  it("leaves the totals row plain", async () => {
    const onRowClick = vi.fn();
    await mount({ onRowClick });
    const totals = rowOf("Total");
    expect(totals.tagName).not.toBe("BUTTON");
    totals.click();
    expect(onRowClick).not.toHaveBeenCalled();
  });

  it("keeps rows plain when no host listens", async () => {
    await mount();
    expect(rowOf("Open").tagName).not.toBe("BUTTON");
    expect(rowOf("Open").dataset.interactive).toBeUndefined();
  });
});
