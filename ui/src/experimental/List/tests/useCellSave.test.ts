import { describe, expect, it, vi } from "vitest";
import { reactive } from "vue";
import { useCellSave } from "../useCellSave";
import type { CellChange, ListColumn } from "../types";

const column: ListColumn = {
  fieldname: "status",
  label: "Status",
  editable: true,
};

function setup(saveCell: (change: CellChange) => unknown) {
  const row = reactive({ name: "A", status: "Open" } as Record<
    string,
    unknown
  >);
  const cells = useCellSave({ rowKey: () => "name", saveCell: () => saveCell });
  return { row, cells };
}

describe("useCellSave", () => {
  it("shows the new value while it saves, then the row once the host writes it", async () => {
    let finish!: () => void;
    const { row, cells } = setup(
      () => new Promise<void>((resolve) => (finish = resolve))
    );
    const saving = cells.save(row, column, "Won");
    expect(cells.valueOf(row, column)).toBe("Won");
    expect(cells.shownRow(row, [column])).toEqual({ name: "A", status: "Won" });
    expect(row.status).toBe("Open");
    row.status = "Won (saved)";
    finish();
    await saving;
    expect(cells.valueOf(row, column)).toBe("Won (saved)");
  });

  it("hands saveCell the row, the column, the value and the old value", async () => {
    const saveCell = vi.fn();
    const { row, cells } = setup(saveCell);
    await cells.save(row, column, "Won");
    expect(saveCell).toHaveBeenCalledWith({
      row,
      column,
      value: "Won",
      previous: "Open",
    });
  });

  it("brings the old value back and keeps the reason when the save fails", async () => {
    const { row, cells } = setup(() =>
      Promise.reject({ messages: ["Status is locked"] })
    );
    await cells.save(row, column, "Won");
    expect(cells.valueOf(row, column)).toBe("Open");
    expect(cells.errorOf(row, column)).toEqual(["Status is locked"]);
    cells.clearError(row, column);
    expect(cells.errorOf(row, column)).toEqual([]);
  });

  it("reads an Error's message", async () => {
    const { row, cells } = setup(() => {
      throw new Error("No permission");
    });
    await cells.save(row, column, "Won");
    expect(cells.errorOf(row, column)).toEqual(["No permission"]);
  });

  it("does not save a value that did not change, empty ones included", async () => {
    const saveCell = vi.fn();
    const { row, cells } = setup(saveCell);
    await cells.save(row, column, "Open");
    row.status = "";
    await cells.save(row, column, null);
    expect(saveCell).not.toHaveBeenCalled();
  });

  it("keeps the row object when no cell of it is saving", () => {
    const { row, cells } = setup(vi.fn());
    expect(cells.shownRow(row, [column])).toBe(row);
  });
});
