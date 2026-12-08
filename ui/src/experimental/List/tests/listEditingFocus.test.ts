import { afterEach, describe, expect, it } from "vitest";
import { reactive } from "vue";
import { cell, mountEditable, press, settle, typeInto } from "./editing";
import { unmountAll } from "./mount";

afterEach(unmountAll);

describe("List grid semantics", () => {
  it("is a grid of gridcells with one Tab stop, the first cell until one is selected", async () => {
    const { root } = await mountEditable();
    expect(root.querySelector("[data-slot='list']")?.getAttribute("role")).toBe(
      "grid"
    );
    expect(cell(root, "status:A").getAttribute("role")).toBe("gridcell");
    const stops = () => [
      ...root.querySelectorAll("[data-list-cell][tabindex='0']"),
    ];
    expect(stops()).toEqual([cell(root, "title:A")]);
    cell(root, "status:B").click();
    await settle();
    expect(stops()).toEqual([cell(root, "status:B")]);
    expect(cell(root, "status:B").getAttribute("aria-selected")).toBe("true");
    expect(cell(root, "status:A").getAttribute("aria-selected")).toBe("false");
  });

  it("a list without editing keeps its table roles", async () => {
    const { root } = await mountEditable({ saveCell: undefined });
    expect(root.querySelector("[data-slot='list']")?.getAttribute("role")).toBe(
      "table"
    );
  });

  it("marks a failed cell invalid and points it at the message", async () => {
    const { root } = await mountEditable({
      saveCell: () => Promise.reject(new Error("Status is locked")),
    });
    cell(root, "status:A").click();
    await settle();
    press(cell(root, "status:A"), "Enter");
    await settle();
    press(await typeInto(root, "status:A", "Lost"), "Enter");
    await settle();
    const failed = cell(root, "status:A");
    expect(failed.getAttribute("aria-invalid")).toBe("true");
    const message = document.getElementById(
      failed.getAttribute("aria-describedby")!
    );
    expect(message?.textContent).toContain("Status is locked");
  });
});

describe("List focus while rows change", () => {
  it("a refresh that drops the edited row ends the editor and the selection", async () => {
    const rows = reactive([
      { name: "A", title: "Acme", status: "Open" },
      { name: "B", title: "Globex", status: "Won" },
    ]);
    const { root } = await mountEditable({ rows });
    cell(root, "status:A").dispatchEvent(
      new MouseEvent("dblclick", { bubbles: true })
    );
    await settle();
    expect(cell(root, "status:A").hasAttribute("data-editing")).toBe(true);
    rows.splice(0, 1);
    await settle();
    expect(root.querySelector("[data-editing], [data-cursor]")).toBeNull();
    rows.unshift({ name: "A", title: "Acme", status: "Open" });
    await settle();
    expect(cell(root, "status:A").hasAttribute("data-cursor")).toBe(false);
  });

  it("keeps focus in the list while the selected cell scrolls out, and returns it", async () => {
    const rows = Array.from({ length: 40 }, (_, index) => ({
      name: `R${index}`,
      title: `Row ${index}`,
      status: "Open",
    }));
    const { root } = await mountEditable({ rows });
    cell(root, "status:R0").click();
    await settle();
    expect(document.activeElement).toBe(cell(root, "status:R0"));
    const viewport = root
      .querySelector<HTMLElement>("[data-list-body]")!
      .closest<HTMLElement>("[data-reka-scroll-area-viewport]")!;
    viewport.scrollTop = 1200;
    viewport.dispatchEvent(new Event("scroll"));
    await settle();
    expect(root.querySelector("[data-list-cell='status:R0']")).toBeNull();
    expect(document.activeElement).toBe(root.querySelector("[data-list-body]"));
    viewport.scrollTop = 0;
    viewport.dispatchEvent(new Event("scroll"));
    await settle();
    expect(document.activeElement).toBe(cell(root, "status:R0"));
  });

  it("copy leaves text the reader selected inside the cell to the browser", async () => {
    const { root } = await mountEditable();
    cell(root, "status:B").click();
    await settle();
    const range = document.createRange();
    range.selectNodeContents(cell(root, "status:B"));
    window.getSelection()!.addRange(range);
    const event = new Event("copy", { bubbles: true, cancelable: true });
    Object.defineProperty(event, "clipboardData", {
      value: { setData: () => {} },
    });
    cell(root, "status:B").dispatchEvent(event);
    expect(event.defaultPrevented).toBe(false);
    window.getSelection()!.removeAllRanges();
  });
});

describe("List sheet look", () => {
  it("draws column lines and header icons only on an editable list", async () => {
    const { root } = await mountEditable({
      columns: [
        {
          fieldname: "status",
          label: "Status",
          editable: true,
          field: { fieldname: "status", fieldtype: "Data" },
        },
        {
          fieldname: "amount",
          label: "Amount",
          icon: "lucide-coins",
          field: { fieldname: "amount", fieldtype: "Int" },
        },
        { fieldname: "note", label: "Note", icon: "" },
      ],
    });
    const header = root.querySelector("[data-slot='list-header']")!;
    expect(header.querySelectorAll(".list-column-line")).toHaveLength(3);
    expect(header.querySelector(".lucide-type")).not.toBeNull();
    expect(header.querySelector(".lucide-coins")).not.toBeNull();
    expect(header.querySelectorAll("[class*='lucide-']")).toHaveLength(2);
    expect(cell(root, "status:A").classList.contains("list-column-line")).toBe(
      true
    );
  });

  it("a list without editing has no lines and no icons", async () => {
    const { root } = await mountEditable({ saveCell: undefined });
    expect(
      root.querySelector(".list-column-line, [class*='lucide-']")
    ).toBeNull();
  });
});

describe("List sheet frame", () => {
  it("an editable list is a closed sheet: full-width row lines", async () => {
    const { root } = await mountEditable();
    const list = root.querySelector<HTMLElement>("[data-slot='list']")!;
    expect(list.classList.contains("list-sheet")).toBe(true);
    const divider = root.querySelector<HTMLElement>(
      "[data-slot='list-divider']"
    )!;
    expect(divider.style.gridColumn).toBe("1 / -1");
  });

  it("a list without editing keeps inset row lines and no sheet frame", async () => {
    const { root } = await mountEditable({ saveCell: undefined });
    expect(root.querySelector(".list-sheet")).toBeNull();
    const divider = root.querySelector<HTMLElement>(
      "[data-slot='list-divider']"
    )!;
    expect(divider.style.gridColumn).toBe("2 / -1");
  });
});
