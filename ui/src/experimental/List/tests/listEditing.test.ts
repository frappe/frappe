import { afterEach, describe, expect, it, vi } from "vitest";
import { reactive } from "vue";
import { List } from "../index";
import type { CellChange, ListColumn, ListRowData } from "../types";
import { flush, mount, unmountAll } from "./mount";

const columns: ListColumn[] = [
  { fieldname: "title", label: "Title", opensRow: true },
  {
    fieldname: "status",
    label: "Status",
    editable: true,
    field: { fieldname: "status", fieldtype: "Data" },
  },
  {
    fieldname: "hot",
    label: "Hot",
    editable: true,
    field: { fieldname: "hot", fieldtype: "Check" },
  },
  {
    fieldname: "owner",
    label: "Owner",
    field: { fieldname: "owner", fieldtype: "Data" },
  },
];
const rowLink = (row: ListRowData) => `/deal/${row.name}`;

function freshRows() {
  return reactive([
    { name: "A", title: "Acme", status: "Open", hot: 0, owner: "x" },
    { name: "B", title: "Globex", status: "Won", hot: 1, owner: "y" },
  ]);
}

afterEach(unmountAll);

async function settle() {
  await new Promise((resolve) => setTimeout(resolve));
  await flush();
}

async function mountEditable(props: Record<string, unknown> = {}) {
  const saveCell = vi.fn(({ row, column, value }: CellChange) => {
    row[column.fieldname] = value;
  });
  // The list loads the field kit once it edits.
  await import("../../../components/Fields/fieldTypes");
  const mounted = await mount(List, {
    columns,
    rows: freshRows(),
    rowLink,
    saveCell,
    ...props,
  });
  await settle();
  return { ...mounted, saveCell };
}

function cell(root: HTMLElement, id: string) {
  return root.querySelector<HTMLElement>(`[data-list-cell="${id}"]`)!;
}

function press(target: Element, key: string, init: KeyboardEventInit = {}) {
  target.dispatchEvent(
    new KeyboardEvent("keydown", {
      key,
      bubbles: true,
      cancelable: true,
      ...init,
    })
  );
}

function clipboard(type: "copy" | "paste", text = "") {
  const event = new Event(type, { bubbles: true, cancelable: true });
  const data = { setData: vi.fn(), getData: () => text };
  Object.defineProperty(event, "clipboardData", { value: data });
  return { event, data };
}

async function typeInto(root: HTMLElement, id: string, text: string) {
  const input = cell(root, id).querySelector("input")!;
  input.value = text;
  input.dispatchEvent(new Event("input", { bubbles: true }));
  await flush();
  return input;
}

describe("List cell editing is opt-in", () => {
  it("a list without saveCell draws no cell marks and its cells still open the row", async () => {
    const { root, router } = await mount(List, {
      columns,
      rows: freshRows(),
      rowLink,
    });
    expect(root.querySelector("[data-list-cell]")).toBeNull();
    root.querySelectorAll<HTMLElement>("[data-slot='list-cell']")[2].click();
    await settle();
    expect(router.currentRoute.value.path).toBe("/deal/A");
  });
});

describe("List cell cursor", () => {
  it("a click selects an editable cell without opening the row", async () => {
    const { root, router } = await mountEditable();
    cell(root, "status:A").click();
    await settle();
    expect(cell(root, "status:A").hasAttribute("data-cursor")).toBe(true);
    expect(cell(root, "status:A").hasAttribute("data-editing")).toBe(false);
    expect(document.activeElement).toBe(cell(root, "status:A"));
    expect(router.currentRoute.value.path).toBe("/");
  });

  it("arrow keys move the cursor", async () => {
    const { root } = await mountEditable();
    cell(root, "status:A").click();
    await settle();
    press(cell(root, "status:A"), "ArrowDown");
    await settle();
    expect(cell(root, "status:B").hasAttribute("data-cursor")).toBe(true);
    press(cell(root, "status:B"), "ArrowLeft");
    await settle();
    expect(cell(root, "title:B").hasAttribute("data-cursor")).toBe(true);
  });

  it("marks only the cells it can edit", async () => {
    const { root } = await mountEditable({
      canEditCell: (row: ListRowData) => row.name !== "B",
    });
    expect(cell(root, "status:A").hasAttribute("data-editable")).toBe(true);
    expect(cell(root, "status:B").hasAttribute("data-editable")).toBe(false);
    expect(cell(root, "owner:A").hasAttribute("data-editable")).toBe(false);
    expect(cell(root, "title:A").hasAttribute("data-editable")).toBe(false);
  });
});

describe("List cell editor", () => {
  it("a second click edits; Enter saves and moves down", async () => {
    const { root, saveCell } = await mountEditable();
    cell(root, "status:A").click();
    await settle();
    cell(root, "status:A").click();
    await settle();
    expect(cell(root, "status:A").hasAttribute("data-editing")).toBe(true);
    const input = await typeInto(root, "status:A", "Lost");
    press(input, "Enter");
    await settle();
    expect(saveCell).toHaveBeenCalledWith(
      expect.objectContaining({ value: "Lost", previous: "Open" })
    );
    expect(cell(root, "status:A").textContent).toContain("Lost");
    expect(cell(root, "status:B").hasAttribute("data-cursor")).toBe(true);
  });

  it("Esc leaves the editor without saving", async () => {
    const { root, saveCell } = await mountEditable();
    cell(root, "status:A").dispatchEvent(
      new MouseEvent("dblclick", { bubbles: true })
    );
    await settle();
    const input = await typeInto(root, "status:A", "Lost");
    press(input, "Escape");
    await settle();
    expect(saveCell).not.toHaveBeenCalled();
    expect(cell(root, "status:A").hasAttribute("data-editing")).toBe(false);
    expect(cell(root, "status:A").textContent).toContain("Open");
  });

  it("typing on the selected cell starts an edit with that text", async () => {
    const { root } = await mountEditable();
    cell(root, "status:A").click();
    await settle();
    press(cell(root, "status:A"), "Q");
    await settle();
    expect(cell(root, "status:A").querySelector("input")?.value).toBe("Q");
  });

  it("a cell it cannot edit never opens an editor", async () => {
    const { root } = await mountEditable({ canEditCell: () => false });
    cell(root, "status:A").dispatchEvent(
      new MouseEvent("dblclick", { bubbles: true })
    );
    await settle();
    expect(cell(root, "status:A").querySelector("input")).toBeNull();
  });

  it("a failed save shows the reason and the old value", async () => {
    const saveCell = vi.fn(() => Promise.reject(new Error("Status is locked")));
    const { root } = await mountEditable({ saveCell });
    cell(root, "status:A").click();
    await settle();
    press(cell(root, "status:A"), "Enter");
    await settle();
    press(await typeInto(root, "status:A", "Lost"), "Enter");
    await settle();
    expect(cell(root, "status:A").hasAttribute("data-invalid")).toBe(true);
    expect(cell(root, "status:A").textContent).toContain("Open");
  });

  it("a Check cell changes on one click", async () => {
    const { root, saveCell } = await mountEditable();
    cell(root, "hot:A").click();
    await settle();
    expect(saveCell).toHaveBeenCalledWith(
      expect.objectContaining({ value: 1, previous: 0 })
    );
  });

  it("Delete clears the selected cell", async () => {
    const { root, saveCell } = await mountEditable();
    cell(root, "status:A").click();
    await settle();
    press(cell(root, "status:A"), "Delete");
    await settle();
    expect(saveCell).toHaveBeenCalledWith(
      expect.objectContaining({ value: null })
    );
  });
});

describe("List cell clipboard", () => {
  it("copies the selected cell's text", async () => {
    const { root } = await mountEditable();
    cell(root, "status:B").click();
    await settle();
    const { event, data } = clipboard("copy");
    cell(root, "status:B").dispatchEvent(event);
    expect(data.setData).toHaveBeenCalledWith("text/plain", "Won");
    expect(event.defaultPrevented).toBe(true);
  });

  it("pastes a block down the column, through parsePaste", async () => {
    const parsePaste = vi.fn((_row, _column, text: string) => ({
      value: text.toUpperCase(),
    }));
    const { root, saveCell } = await mountEditable({ parsePaste });
    cell(root, "status:A").click();
    await settle();
    cell(root, "status:A").dispatchEvent(
      clipboard("paste", "lost\nopen\n").event
    );
    await settle();
    expect(saveCell).toHaveBeenCalledTimes(2);
    expect(saveCell.mock.calls.map(([change]) => change.value)).toEqual([
      "LOST",
      "OPEN",
    ]);
  });
});

describe("List open and cell menu", () => {
  it("a click on the opening column emits open and follows the row's link", async () => {
    const onOpen = vi.fn();
    const { root, router } = await mountEditable({ onOpen });
    cell(root, "title:A").click();
    await settle();
    expect(onOpen).toHaveBeenCalledWith(
      expect.objectContaining({ row: expect.objectContaining({ name: "A" }) })
    );
    expect(router.currentRoute.value.path).toBe("/deal/A");
  });

  it("open's preventDefault keeps the row's link from navigating", async () => {
    const { root, router } = await mountEditable({
      onOpen: ({ event }: { event: Event }) => event.preventDefault(),
    });
    cell(root, "title:A").click();
    await settle();
    expect(router.currentRoute.value.path).toBe("/");
  });

  it("Enter on the opening column follows the row's link", async () => {
    const { root, router } = await mountEditable();
    cell(root, "status:A").click();
    await settle();
    press(cell(root, "status:A"), "ArrowLeft");
    await settle();
    press(cell(root, "title:A"), "Enter");
    await settle();
    expect(router.currentRoute.value.path).toBe("/deal/A");
  });

  it("a right-click emits cell-menu and takes the browser's menu; Shift keeps it", async () => {
    const onCellMenu = vi.fn();
    const { root } = await mountEditable({ onCellMenu });
    const plain = new MouseEvent("contextmenu", {
      bubbles: true,
      cancelable: true,
    });
    cell(root, "owner:B").dispatchEvent(plain);
    expect(plain.defaultPrevented).toBe(true);
    expect(onCellMenu).toHaveBeenCalledWith(
      expect.objectContaining({
        column: expect.objectContaining({ fieldname: "owner" }),
      })
    );
    const shifted = new MouseEvent("contextmenu", {
      bubbles: true,
      cancelable: true,
      shiftKey: true,
    });
    cell(root, "owner:B").dispatchEvent(shifted);
    expect(shifted.defaultPrevented).toBe(false);
    expect(onCellMenu).toHaveBeenCalledTimes(1);
  });

  it("without a cell-menu listener the browser keeps its menu", async () => {
    const { root } = await mountEditable();
    const event = new MouseEvent("contextmenu", {
      bubbles: true,
      cancelable: true,
    });
    cell(root, "owner:B").dispatchEvent(event);
    expect(event.defaultPrevented).toBe(false);
  });
});

describe("List column resize with editing on", () => {
  it("drags and resets a column without selecting or editing a cell", async () => {
    const onColumnResize = vi.fn();
    const onColumnReset = vi.fn();
    const { root } = await mountEditable({ onColumnResize, onColumnReset });
    const handle = root.querySelectorAll<HTMLElement>(".cursor-col-resize")[1];
    handle.dispatchEvent(
      new PointerEvent("pointerdown", {
        bubbles: true,
        cancelable: true,
        clientX: 100,
      })
    );
    window.dispatchEvent(new PointerEvent("pointermove", { clientX: 180 }));
    window.dispatchEvent(new PointerEvent("pointerup", { clientX: 180 }));
    handle.dispatchEvent(
      new MouseEvent("dblclick", { bubbles: true, cancelable: true })
    );
    await settle();
    expect(onColumnResize).toHaveBeenCalledWith({
      fieldname: "status",
      width: "80px",
    });
    expect(onColumnReset).toHaveBeenCalledWith({ fieldname: "status" });
    expect(root.querySelector("[data-cursor], [data-editing]")).toBeNull();
  });
});
