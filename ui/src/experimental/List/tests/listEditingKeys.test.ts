import { afterEach, describe, expect, it } from "vitest";
import { cell, mountEditable, press, settle, typeInto } from "./editing";
import { unmountAll } from "./mount";

afterEach(unmountAll);

async function selectCell(root: HTMLElement, id: string) {
  cell(root, id).click();
  await settle();
}

describe("List keys on the selected cell", () => {
  it("Space toggles a Check cell", async () => {
    const { root, saveCell } = await mountEditable();
    await selectCell(root, "hot:A");
    saveCell.mockClear();
    const space = new KeyboardEvent("keydown", {
      key: " ",
      bubbles: true,
      cancelable: true,
    });
    cell(root, "hot:A").dispatchEvent(space);
    await settle();
    expect(space.defaultPrevented).toBe(true);
    expect(saveCell).toHaveBeenCalledWith(
      expect.objectContaining({ value: 0, previous: 1 })
    );
  });

  it("Space starts an edit on a text cell, so the page never scrolls", async () => {
    const { root } = await mountEditable();
    await selectCell(root, "status:A");
    const space = new KeyboardEvent("keydown", {
      key: " ",
      bubbles: true,
      cancelable: true,
    });
    cell(root, "status:A").dispatchEvent(space);
    await settle();
    expect(space.defaultPrevented).toBe(true);
    expect(cell(root, "status:A").querySelector("input")?.value).toBe(" ");
  });

  it("an emoji starts an edit with itself", async () => {
    const { root } = await mountEditable();
    await selectCell(root, "status:A");
    press(cell(root, "status:A"), "😀");
    await settle();
    expect(cell(root, "status:A").querySelector("input")?.value).toBe("😀");
  });

  it("a key on a Select cell opens its editor", async () => {
    const { root } = await mountEditable();
    await selectCell(root, "stage:A");
    press(cell(root, "stage:A"), "w");
    await settle();
    expect(cell(root, "stage:A").hasAttribute("data-editing")).toBe(true);
  });

  it("saves typed text in a number cell as a number, and empty as empty", async () => {
    const { root, saveCell } = await mountEditable();
    await selectCell(root, "amount:A");
    press(cell(root, "amount:A"), "1");
    await settle();
    press(await typeInto(root, "amount:A", "1,250"), "Enter");
    await settle();
    expect(saveCell).toHaveBeenLastCalledWith(
      expect.objectContaining({ value: 1250 })
    );
    await selectCell(root, "amount:A");
    press(cell(root, "amount:A"), "Enter");
    await settle();
    press(await typeInto(root, "amount:A", ""), "Enter");
    await settle();
    expect(saveCell).toHaveBeenLastCalledWith(
      expect.objectContaining({ value: "" })
    );
  });
});

describe("List keys in an open editor", () => {
  it("Tab saves and moves right, Shift+Tab saves and moves left", async () => {
    const { root, saveCell } = await mountEditable();
    await selectCell(root, "status:A");
    press(cell(root, "status:A"), "Enter");
    await settle();
    press(await typeInto(root, "status:A", "Lost"), "Tab");
    await settle();
    expect(saveCell).toHaveBeenCalledWith(
      expect.objectContaining({ value: "Lost" })
    );
    expect(cell(root, "hot:A").hasAttribute("data-cursor")).toBe(true);
    await selectCell(root, "status:B");
    press(cell(root, "status:B"), "Enter");
    await settle();
    press(await typeInto(root, "status:B", "Open"), "Tab", { shiftKey: true });
    await settle();
    expect(saveCell).toHaveBeenLastCalledWith(
      expect.objectContaining({ value: "Open" })
    );
    expect(cell(root, "title:B").hasAttribute("data-cursor")).toBe(true);
  });

  it("Esc keeps the cell selected; a second Esc clears it", async () => {
    const { root } = await mountEditable();
    await selectCell(root, "status:A");
    press(cell(root, "status:A"), "Enter");
    await settle();
    press(cell(root, "status:A").querySelector("input")!, "Escape");
    await settle();
    expect(cell(root, "status:A").hasAttribute("data-editing")).toBe(false);
    expect(cell(root, "status:A").hasAttribute("data-cursor")).toBe(true);
    press(cell(root, "status:A"), "Escape");
    await settle();
    expect(cell(root, "status:A").hasAttribute("data-cursor")).toBe(false);
  });
});

describe("List Rating cell", () => {
  it("changes on one click on a star", async () => {
    const { root, saveCell } = await mountEditable();
    const stars = cell(root, "score:A").querySelectorAll<HTMLElement>(
      "button, [role='radio'], svg"
    );
    expect(stars.length).toBeGreaterThan(0);
    stars[stars.length - 1].dispatchEvent(
      new MouseEvent("click", { bubbles: true })
    );
    await settle();
    expect(saveCell).toHaveBeenCalledWith(
      expect.objectContaining({
        column: expect.objectContaining({ fieldname: "score" }),
      })
    );
  });
});
