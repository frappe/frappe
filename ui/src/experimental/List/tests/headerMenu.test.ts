// A right-click on a header cell opens its column menu; the List runs sort and Reset width and emits the rest.
import { afterEach, describe, expect, it, vi } from "vitest";
import { nextTick, reactive, ref } from "vue";

const phone = ref(false);
vi.mock("../../../composables/usePhone", () => ({ usePhone: () => phone }));

import { List } from "../index";
import { flush, mount, unmountAll } from "./mount";

const columns = [
  { fieldname: "name", label: "Name" },
  { fieldname: "status", label: "Status" },
  { fieldname: "amount", label: "Amount", align: "right" as const },
];
const rows = [{ name: "A", status: "Open", amount: 10 }];
const insertableColumns = [
  { fieldname: "territory", label: "Territory" },
  { fieldname: "source", label: "Source" },
];

afterEach(() => {
  unmountAll();
  phone.value = false;
});

async function settle() {
  for (let i = 0; i < 5; i++) await nextTick();
  await new Promise((resolve) => setTimeout(resolve, 0));
}

function headerCells(root: HTMLElement) {
  return [...root.querySelectorAll<HTMLElement>("[data-slot='list-header-cell']")];
}

async function rightClick(element: Element) {
  const event = new MouseEvent("contextmenu", {
    bubbles: true,
    cancelable: true,
    clientX: 10,
    clientY: 10,
  });
  element.dispatchEvent(event);
  await settle();
  return event;
}

function menuItems() {
  return [...document.querySelectorAll<HTMLElement>("[role='menuitem']")];
}

function menuLabels() {
  return menuItems().map((item) => item.textContent?.trim());
}

function menuItem(label: string) {
  return menuItems().find((item) => item.textContent?.trim() === label);
}

async function pick(label: string) {
  menuItem(label)!.click();
  await settle();
}

/** A List whose host listens to every header menu event, with a bound sort. */
async function mountWithMenu(props: Record<string, unknown> = {}) {
  const state = reactive({ sort: [] as { fieldname: string; direction: string }[] });
  const events = {
    filter: vi.fn(),
    groupBy: vi.fn(),
    insert: vi.fn(),
    move: vi.fn(),
    hide: vi.fn(),
    reset: vi.fn(),
  };
  const { root } = await mount(List, {
    columns,
    rows,
    insertableColumns,
    groupByFieldnames: ["status"],
    get sort() {
      return state.sort;
    },
    "onUpdate:sort": (value: typeof state.sort) => (state.sort = value),
    onColumnFilter: events.filter,
    onColumnGroupBy: events.groupBy,
    onColumnInsert: events.insert,
    onColumnMove: events.move,
    onColumnHide: events.hide,
    onColumnReset: events.reset,
    ...props,
  });
  return { root, state, events };
}

describe("List header menu", () => {
  it("lists the groups in order on a column the host can group", async () => {
    const { root } = await mountWithMenu();
    await rightClick(headerCells(root)[1]);
    expect(menuLabels()).toEqual([
      "Sort ascending",
      "Sort descending",
      "Filter by Status",
      "Group by Status",
      "Insert column left",
      "Insert column right",
      "Move left",
      "Move right",
      "Hide column",
    ]);
    const groups = document.querySelectorAll("[data-slot='group']");
    expect(groups).toHaveLength(5);
  });

  it("offers only Sort when the host binds the sort and listens to nothing else", async () => {
    const { root } = await mount(List, { columns, rows, sort: [], "onUpdate:sort": () => {} });
    await rightClick(headerCells(root)[1]);
    expect(menuLabels()).toEqual(["Sort ascending", "Sort descending"]);
  });

  it("keeps the browser's menu when the menu would be empty", async () => {
    const { root } = await mount(List, { columns, rows });
    const event = await rightClick(headerCells(root)[1]);
    expect(event.defaultPrevented).toBe(false);
    expect(menuItems()).toHaveLength(0);
  });

  it("has no menu on a phone", async () => {
    phone.value = true;
    const { root } = await mountWithMenu();
    const event = await rightClick(headerCells(root)[1]);
    expect(event.defaultPrevented).toBe(false);
    expect(menuItems()).toHaveLength(0);
  });

  it("darkens the label of the cell whose menu is open, with no box", async () => {
    const { root } = await mountWithMenu();
    const cell = headerCells(root)[1].parentElement!;
    expect(cell.className).not.toContain("text-ink-gray-8");
    await rightClick(headerCells(root)[1]);
    expect(cell.className).toContain("text-ink-gray-8");
    expect(cell.className).not.toContain("bg-");
  });
});

describe("List header menu sort", () => {
  it("sorts by the column, checks the direction in effect and offers Remove sort", async () => {
    const { root, state } = await mountWithMenu();
    await rightClick(headerCells(root)[1]);
    expect(menuItem("Sort ascending")!.querySelector("[aria-label='Selected']")).toBeNull();
    expect(menuItem("Remove sort")).toBeUndefined();

    await pick("Sort descending");
    expect(state.sort).toEqual([{ fieldname: "status", direction: "desc" }]);

    await rightClick(headerCells(root)[1]);
    expect(menuItem("Sort descending")!.querySelector("[aria-label='Selected']")).not.toBeNull();
    expect(menuItem("Sort ascending")!.querySelector("[aria-label='Selected']")).toBeNull();
    await pick("Remove sort");
    expect(state.sort).toEqual([]);
  });

  it("offers Remove sort only on the sorted column", async () => {
    const { root, state } = await mountWithMenu();
    state.sort = [{ fieldname: "status", direction: "asc" }];
    await flush();
    await rightClick(headerCells(root)[0]);
    expect(menuItem("Remove sort")).toBeUndefined();
  });

  it("has no sort rows on a column with sortable false", async () => {
    const { root } = await mountWithMenu({
      columns: [columns[0], { ...columns[1], sortable: false }, columns[2]],
    });
    await rightClick(headerCells(root)[1]);
    expect(menuLabels()).not.toContain("Sort ascending");
    expect(menuLabels()[0]).toBe("Filter by Status");
  });

  it("has no sort rows when the List is not sortable", async () => {
    const { root } = await mount(List, { columns, rows, onColumnHide: () => {} });
    await rightClick(headerCells(root)[1]);
    expect(menuLabels()).toEqual(["Hide column"]);
  });
});

describe("List header menu actions", () => {
  it("emits filter, group by and hide for the column", async () => {
    const { root, events } = await mountWithMenu();
    await rightClick(headerCells(root)[1]);
    await pick("Filter by Status");
    expect(events.filter).toHaveBeenCalledWith({ fieldname: "status" });

    await rightClick(headerCells(root)[1]);
    await pick("Group by Status");
    expect(events.groupBy).toHaveBeenCalledWith({ fieldname: "status" });

    await rightClick(headerCells(root)[1]);
    await pick("Hide column");
    expect(events.hide).toHaveBeenCalledWith({ fieldname: "status" });
  });

  it("offers Group by only on the columns the host names", async () => {
    const { root } = await mountWithMenu();
    await rightClick(headerCells(root)[2]);
    expect(menuLabels()).not.toContain("Group by Amount");
  });

  it("emits a move, and disables Move left on the first column and Move right on the last", async () => {
    const { root, events } = await mountWithMenu();
    await rightClick(headerCells(root)[0]);
    expect(menuItem("Move left")!.hasAttribute("data-disabled")).toBe(true);
    expect(menuItem("Move right")!.hasAttribute("data-disabled")).toBe(false);
    await pick("Move right");
    expect(events.move).toHaveBeenCalledWith({ fieldname: "name", before: "amount" });

    await rightClick(headerCells(root)[1]);
    await pick("Move right");
    expect(events.move).toHaveBeenLastCalledWith({ fieldname: "status", before: null });

    await rightClick(headerCells(root)[2]);
    expect(menuItem("Move right")!.hasAttribute("data-disabled")).toBe(true);
    await pick("Move left");
    expect(events.move).toHaveBeenLastCalledWith({ fieldname: "amount", before: "status" });
  });

  it("offers Reset width only on a column with a width, and emits column-reset", async () => {
    const { root, events } = await mountWithMenu({
      columns: [columns[0], { ...columns[1], width: "200px" }, columns[2]],
    });
    await rightClick(headerCells(root)[0]);
    expect(menuItem("Reset width")).toBeUndefined();

    await rightClick(headerCells(root)[1]);
    await pick("Reset width");
    expect(events.reset).toHaveBeenCalledWith({ fieldname: "status" });
  });

  it("disables Insert column when the host has no columns to add", async () => {
    const { root } = await mountWithMenu({ insertableColumns: [] });
    await rightClick(headerCells(root)[1]);
    expect(menuItem("Insert column left")!.hasAttribute("data-disabled")).toBe(true);
  });
});

describe("List header menu Insert column", () => {
  it("opens the field picker with the menu still open", async () => {
    const { root } = await mountWithMenu();
    await rightClick(headerCells(root)[1]);
    menuItem("Insert column right")!.focus();
    await pick("Insert column right");
    expect(menuItem("Insert column right")).toBeDefined();
    const options = [...document.querySelectorAll("[role='option']")];
    expect(options.map((option) => option.textContent?.trim())).toEqual(["Territory", "Source"]);
  });

  it("emits the insert with the side and the field picked, then closes the menu", async () => {
    const { root, events } = await mountWithMenu();
    await rightClick(headerCells(root)[1]);
    menuItem("Insert column left")!.focus();
    await pick("Insert column left");
    const option = [...document.querySelectorAll<HTMLElement>("[role='option']")].find(
      (entry) => entry.textContent?.trim() === "Source"
    )!;
    option.click();
    await settle();
    await settle();
    expect(events.insert).toHaveBeenCalledWith({
      fieldname: "status",
      side: "left",
      field: { fieldname: "source", label: "Source" },
    });
    expect(menuItems()).toHaveLength(0);
  });

  it("Escape closes the picker and gives focus back to the menu row", async () => {
    const { root } = await mountWithMenu();
    await rightClick(headerCells(root)[1]);
    menuItem("Insert column right")!.focus();
    await pick("Insert column right");
    const target = document.activeElement ?? document.body;
    target.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
    await settle();
    expect(document.querySelectorAll("[role='option']")).toHaveLength(0);
    expect(menuItems()).toHaveLength(9);
    expect(document.activeElement).toBe(menuItem("Insert column right"));
  });
});

describe("List header menu host options", () => {
  const actions = { fieldname: "_actions", label: "", sortable: false, menu: false };

  it("has no menu on a column with menu false, and Move steps over menu columns only", async () => {
    const { root } = await mountWithMenu({ columns: [...columns, actions] });
    const event = await rightClick(headerCells(root)[3]);
    expect(event.defaultPrevented).toBe(false);
    expect(menuItems()).toHaveLength(0);

    await rightClick(headerCells(root)[2]);
    expect(menuItem("Move right")!.hasAttribute("data-disabled")).toBe(true);
  });

  it("offers Filter by only on filterable columns when the host names them", async () => {
    const { root } = await mountWithMenu({ filterableFieldnames: ["name"] });
    await rightClick(headerCells(root)[1]);
    expect(menuLabels()).not.toContain("Filter by Status");
    await rightClick(headerCells(root)[0]);
    expect(menuLabels()).toContain("Filter by Name");
  });

  it("checks Group by on the column the list is grouped by", async () => {
    const { root } = await mountWithMenu({ groupedFieldname: "status" });
    await rightClick(headerCells(root)[1]);
    expect(menuItem("Group by Status")!.querySelector("[aria-label='Selected']")).not.toBeNull();
  });

  it("exports the pieces a host's own header reuses", async () => {
    const list = await import("../index");
    expect(list.headerMenuGroups).toBeTypeOf("function");
    expect(list.useColumnDrag).toBeTypeOf("function");
    expect(list.ListColumnPicker).toBeDefined();
    expect(list.ListColumnDragLayer).toBeDefined();
  });
});
