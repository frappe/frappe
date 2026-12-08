import { afterEach, describe, expect, it } from "vitest";
import { defineComponent, h, ref } from "vue";
import { List } from "../index";
import { flush, mount, unmountAll } from "./mount";

const columns = [
  { fieldname: "name", label: "Name" },
  {
    fieldname: "amount",
    label: "Amount",
    align: "right" as const,
    width: "120px",
  },
];
const rows = [
  { name: "A", amount: 10 },
  { name: "B", amount: 20 },
];

afterEach(unmountAll);

function list(root: HTMLElement) {
  return root.querySelector<HTMLElement>("[data-slot='list']")!;
}

describe("List sticky first column", () => {
  it("pins the checkbox lane and the first column in the header, rows and footer", async () => {
    const { root } = await mount(
      List,
      { columns, rows, stickyFirstColumn: true },
      { "column-footer": () => "total" }
    );
    const row = root.querySelector("[data-slot='list-row']")!;
    expect(row.querySelectorAll(".list-sticky-check")).toHaveLength(1);
    expect(row.querySelectorAll(".list-sticky-first")).toHaveLength(1);
    expect(
      root.querySelectorAll("[data-slot='list-header'] .list-sticky")
    ).toHaveLength(2);
    expect(root.querySelectorAll(".list-footer .list-sticky")).toHaveLength(2);
    expect(list(root).hasAttribute("data-sticky-first")).toBe(true);
  });

  it("pins nothing unless asked", async () => {
    const { root } = await mount(List, { columns, rows });
    expect(root.querySelector(".list-sticky")).toBeNull();
    expect(list(root).hasAttribute("data-sticky-first")).toBe(false);
  });
});

describe("List footer row", () => {
  it("draws one cell per column on the list's tracks, aligned as the column", async () => {
    const { root } = await mount(
      List,
      { columns, rows },
      {
        "column-footer": ({ column }: { column: { label: string } }) =>
          `Sum of ${column.label}`,
      }
    );
    const footer = root.querySelector<HTMLElement>(".list-footer")!;
    const cells = footer.querySelectorAll("[role='cell']");
    expect(cells).toHaveLength(2);
    expect(cells[1].textContent).toBe("Sum of Amount");
    expect(cells[1].className).toContain("justify-end");
    expect(footer.style.gridTemplateColumns).toBe("2rem minmax(0, 2fr) 120px");
    expect(footer.style.height).toBe("40px");
  });

  it("is absent without the slot or without rows", async () => {
    const bare = await mount(List, { columns, rows });
    expect(bare.root.querySelector(".list-footer")).toBeNull();
    const empty = await mount(
      List,
      { columns, rows: [] },
      { "column-footer": () => "x" }
    );
    expect(empty.root.querySelector(".list-footer")).toBeNull();
  });
});

describe("List header suffix lane", () => {
  it("adds a lane after the last column and draws the slot in the header", async () => {
    const { root } = await mount(
      List,
      { columns, rows },
      { "header-suffix": () => h("button", { "aria-label": "Add column" }) }
    );
    const header = root.querySelector("[data-slot='list-header']")!;
    expect(header.querySelector("[aria-label='Add column']")).not.toBeNull();
    expect(list(root).getAttribute("style")).toContain("2.75rem");
  });
});

describe("List rows, loading rows and empty state", () => {
  it("rows without a footer slot show neither the empty state nor the loading rows", async () => {
    for (const loading of [false, true]) {
      const { root } = await mount(List, { columns, rows, loading });
      expect(root.textContent).not.toContain("No records");
      expect(root.querySelectorAll("[data-slot='list-row']")).toHaveLength(2);
      unmountAll();
    }
  });

  it("rows with a footer slot show the footer and no empty state", async () => {
    const { root } = await mount(
      List,
      { columns, rows, loading: true },
      { "column-footer": () => "total" }
    );
    expect(root.textContent).not.toContain("No records");
    expect(root.querySelectorAll("[data-slot='list-row']")).toHaveLength(2);
    expect(root.querySelector(".list-footer")).not.toBeNull();
  });
});

describe("List header suffix lane follows its slot", () => {
  it("adds and drops the lane as the parent gives and takes the slot", async () => {
    const shown = ref(false);
    const Host = defineComponent(
      () => () =>
        h(
          List,
          { columns, rows },
          shown.value ? { "header-suffix": () => "+" } : {}
        )
    );
    const { root } = await mount(Host);
    const style = () =>
      root.querySelector("[data-slot='list']")!.getAttribute("style");
    expect(style()).not.toContain("2.75rem");
    shown.value = true;
    await flush();
    expect(style()).toContain("2.75rem");
    shown.value = false;
    await flush();
    expect(style()).not.toContain("2.75rem");
  });
});

describe("List sticky editable list", () => {
  it("pins the same lanes as a plain list and cuts the lines at the scroll offset", async () => {
    const { root } = await mount(
      List,
      { columns, rows, saveCell: () => {}, stickyFirstColumn: true },
      { "column-footer": () => "total" }
    );
    const list = root.querySelector<HTMLElement>("[data-slot='list']")!;
    expect(list.hasAttribute("data-sticky-first")).toBe(true);
    expect(list.style.getPropertyValue("--list-scroll-x")).toBe("0px");
    expect(list.style.getPropertyValue("--list-gap")).toBe("");
    const row = root.querySelector("[data-slot='list-row']")!;
    expect(
      row.querySelector(".list-sticky-first")?.hasAttribute("data-list-cell")
    ).toBe(true);
    expect(root.querySelector(".list-column-line, .list-sheet")).toBeNull();
    expect(
      root.querySelector(".list-footer .list-footer-border")
    ).not.toBeNull();
  });
});
