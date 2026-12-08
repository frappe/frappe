import { afterEach, describe, expect, it, vi } from "vitest";
import { defineComponent, h, ref } from "vue";
import { List } from "../index";
import { cell, columns, freshRows, mountEditable, settle } from "./editing";
import { mount, unmountAll } from "./mount";

afterEach(unmountAll);

describe("List fixes found by the CRM build", () => {
  it("the first click on a list with nothing selected only selects", async () => {
    const { root } = await mountEditable();
    const target = cell(root, "status:A");
    // A browser focuses the cell between the press and the click.
    target.dispatchEvent(
      new MouseEvent("mousedown", { bubbles: true, cancelable: true })
    );
    target.focus();
    target.click();
    await settle();
    expect(target.hasAttribute("data-cursor")).toBe(true);
    expect(target.hasAttribute("data-editing")).toBe(false);
    target.dispatchEvent(
      new MouseEvent("mousedown", { bubbles: true, cancelable: true })
    );
    target.click();
    await settle();
    expect(target.hasAttribute("data-editing")).toBe(true);
  });

  it("a press in a picker's list does not save the editor before the pick", async () => {
    const { root, saveCell } = await mountEditable();
    cell(root, "stage:A").dispatchEvent(
      new MouseEvent("dblclick", { bubbles: true })
    );
    await settle();
    expect(cell(root, "stage:A").hasAttribute("data-editing")).toBe(true);
    // reka's Select list sits outside the cell, with no popper wrapper.
    const listbox = document.createElement("div");
    listbox.setAttribute("role", "listbox");
    const option = document.createElement("div");
    listbox.appendChild(option);
    document.body.appendChild(listbox);
    option.dispatchEvent(new PointerEvent("pointerdown", { bubbles: true }));
    await settle();
    expect(cell(root, "stage:A").hasAttribute("data-editing")).toBe(true);
    expect(saveCell).not.toHaveBeenCalled();
    listbox.remove();
  });

  it("a cell-menu listener the host adds after mount gets the event", async () => {
    const onCellMenu = vi.fn();
    const listening = ref(false);
    const rows = freshRows();
    const Host = defineComponent(
      () => () =>
        h(List, {
          columns,
          rows,
          saveCell: () => {},
          ...(listening.value ? { onCellMenu } : {}),
        })
    );
    const { root } = await mount(Host);
    await settle();
    const first = new MouseEvent("contextmenu", {
      bubbles: true,
      cancelable: true,
    });
    cell(root, "owner:A").dispatchEvent(first);
    expect(first.defaultPrevented).toBe(false);
    listening.value = true;
    await settle();
    const second = new MouseEvent("contextmenu", {
      bubbles: true,
      cancelable: true,
    });
    cell(root, "owner:A").dispatchEvent(second);
    expect(second.defaultPrevented).toBe(true);
    expect(onCellMenu).toHaveBeenCalledTimes(1);
  });
});

describe("List header in an editable list", () => {
  it("draws the header-cell slot in place of the label", async () => {
    const rows = freshRows();
    const { root } = await mount(
      List,
      { columns, rows, saveCell: () => {} },
      {
        "header-cell": ({ column }: { column: { label: string } }) =>
          `[${column.label}]`,
      }
    );
    const header = root.querySelector("[data-slot='list-header']")!;
    expect(header.textContent).toContain("[Status]");
    expect(header.textContent).not.toMatch(/(^|[^[])Status(?!\])/);
  });

  it("drops the resize handle of a column with resizable false", async () => {
    const rows = freshRows();
    const fixed = columns.map((column) =>
      column.fieldname === "status" ? { ...column, resizable: false } : column
    );
    const { root } = await mount(List, {
      columns: fixed,
      rows,
      saveCell: () => {},
    });
    const headerCells = root.querySelectorAll(
      "[data-slot='list-header'] > div"
    );
    const handles = (index: number) =>
      headerCells[index].querySelectorAll(".cursor-col-resize").length;
    const statusIndex =
      fixed.findIndex((column) => column.fieldname === "status") + 1;
    expect(handles(statusIndex)).toBe(0);
    expect(handles(statusIndex + 1)).toBe(1);
  });
});
