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
    await Promise.resolve();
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

  it("runs one cell's saves in order and shows the newest value throughout", async () => {
    const calls: string[] = [];
    const finishers: Array<() => void> = [];
    const { row, cells } = setup(({ value }) => {
      calls.push(String(value));
      return new Promise<void>((resolve) => finishers.push(resolve));
    });
    const first = cells.save(row, column, "Won");
    const second = cells.save(row, column, "Lost");
    await Promise.resolve();
    expect(calls).toEqual(["Won"]);
    row.status = "Won";
    finishers[0]();
    await first;
    expect(cells.valueOf(row, column)).toBe("Lost");
    await Promise.resolve();
    expect(calls).toEqual(["Won", "Lost"]);
    row.status = "Lost";
    finishers[1]();
    await second;
    expect(cells.valueOf(row, column)).toBe("Lost");
  });

  it("drops an older save's error once the newer save succeeds", async () => {
    let call = 0;
    const { row, cells } = setup(() => {
      call += 1;
      if (call === 1) return Promise.reject(new Error("Locked"));
      row.status = "Lost";
    });
    const first = cells.save(row, column, "Won");
    const second = cells.save(row, column, "Lost");
    await Promise.all([first, second]);
    expect(cells.errorOf(row, column)).toEqual([]);
    expect(cells.valueOf(row, column)).toBe("Lost");
  });

  it("lets the newest save's failure bring back the saved value", async () => {
    let call = 0;
    const { row, cells } = setup(({ value }) => {
      call += 1;
      if (call === 2) return Promise.reject(new Error("Locked"));
      row.status = value;
    });
    await Promise.all([
      cells.save(row, column, "Won"),
      cells.save(row, column, "Lost"),
    ]);
    expect(cells.errorOf(row, column)).toEqual(["Locked"]);
    expect(cells.valueOf(row, column)).toBe("Won");
  });

  it("clears the cell's error when a later save succeeds", async () => {
    let fail = true;
    const { row, cells } = setup(() => {
      if (fail) throw new Error("Locked");
    });
    await cells.save(row, column, "Won");
    expect(cells.errorOf(row, column)).toEqual(["Locked"]);
    fail = false;
    await cells.save(row, column, "Won");
    expect(cells.errorOf(row, column)).toEqual([]);
  });
});
