import { afterEach, describe, expect, it, vi } from "vitest";
import { createApp, h, nextTick } from "vue";
import type { App } from "vue";

vi.mock("frappe-ui", async (importOriginal) => ({
  ...((await importOriginal()) as Record<string, unknown>),
  ...(await import("./menuStubs")),
}));

import Grid from "../Grid.vue";

let app: App | undefined;
let host: HTMLElement | undefined;

afterEach(() => {
  app?.unmount();
  host?.remove();
  app = undefined;
  host = undefined;
});

function render(props: Record<string, unknown> = {}) {
  const onEdit = vi.fn();
  host = document.createElement("div");
  document.body.appendChild(host);
  app = createApp({
    render: () =>
      h(Grid, {
        columns: [{ fieldname: "qty" }],
        modelValue: [{ name: "a", qty: 1 }],
        onEdit,
        ...props,
      }),
  });
  app.mount(host);
  return { grid: host, onEdit };
}

function click(element: Element) {
  element.dispatchEvent(new MouseEvent("click", { bubbles: true }));
  return nextTick();
}

function buttonLabels(grid: HTMLElement): string[] {
  return [...grid.querySelectorAll("button")].map((b) => b.textContent?.trim() ?? "");
}

describe("Grid rowClickEdits", () => {
  it("emits edit on a row click with the prop", async () => {
    const { grid, onEdit } = render({ rowClickEdits: true });
    await click(grid.querySelector(".grid-cell")!);
    expect(onEdit).toHaveBeenCalledOnce();
    expect(onEdit.mock.calls[0][0]).toMatchObject({ row: { name: "a" }, index: 0 });
  });

  it("keeps a row click inert without the prop", async () => {
    const { grid, onEdit } = render();
    await click(grid.querySelector(".grid-cell")!);
    expect(onEdit).not.toHaveBeenCalled();
    expect(grid.querySelector(".grid-read-cells")).toBeNull();
  });

  it("keeps a click on the drag handle from opening the row", async () => {
    const { grid, onEdit } = render({ rowClickEdits: true });
    await click(grid.querySelector(".grid-drag-handle")!);
    expect(onEdit).not.toHaveBeenCalled();
  });

  it("makes the cells inert, as in a disabled grid", () => {
    const { grid } = render({ rowClickEdits: true });
    expect(grid.querySelector(".grid-read-cells")).not.toBeNull();
  });

  it("keeps Add Row, select and Delete", async () => {
    const { grid, onEdit } = render({ rowClickEdits: true });
    expect(buttonLabels(grid)).toContain("Add Row");
    await click(grid.querySelector('[aria-label="Select row 1"]')!);
    expect(buttonLabels(grid)).toContain("Delete (1)");
    // selecting a row does not open it
    expect(onEdit).not.toHaveBeenCalled();
  });

  it("keeps the row menu's insert actions", () => {
    const { grid } = render({ rowClickEdits: true });
    const items = [...grid.querySelectorAll("[data-menu-item]")].map((i) =>
      i.getAttribute("data-menu-item")
    );
    expect(items).toEqual(["Edit", "Insert Above", "Insert Below", "Duplicate"]);
  });

  it("shows no row keys, which work only while cells take typing", () => {
    const { grid } = render({ rowClickEdits: true });
    expect(grid.querySelectorAll("[data-menu-suffix]")).toHaveLength(0);
  });
});
