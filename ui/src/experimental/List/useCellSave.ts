import { reactive } from "vue";
import { translate as __ } from "../../utils/translate";
import type { CellChange, ListColumn, ListRowData } from "./types";

interface Pending {
  value: unknown;
  /** The row's value when the save began; once the host writes the row, it wins. */
  base: unknown;
}

/**
 * The save side of cell editing: a cell shows its new value while it saves, and a failed
 * save shows its message on the cell while the old value comes back. Rows stay the host's.
 */
export function useCellSave(options: {
  rowKey: () => string;
  saveCell: () => ((change: CellChange) => unknown) | undefined;
}) {
  const pending = reactive(new Map<string, Pending>());
  const errors = reactive(new Map<string, string[]>());

  /** A fieldname has no colon, so the id stays unique whatever the row key holds. */
  function cellId(row: ListRowData, column: ListColumn): string {
    return `${column.fieldname}:${String(row[options.rowKey()])}`;
  }

  function valueOf(row: ListRowData, column: ListColumn): unknown {
    const entry = pending.get(cellId(row, column));
    const stored = row[column.fieldname];
    return entry && Object.is(stored, entry.base) ? entry.value : stored;
  }

  /** The row as its cells show it: the same object unless one of its cells is saving. */
  function shownRow(row: ListRowData, columns: ListColumn[]): ListRowData {
    let shown = row;
    for (const column of columns) {
      const value = valueOf(row, column);
      if (Object.is(value, row[column.fieldname])) continue;
      if (shown === row) shown = { ...row };
      shown[column.fieldname] = value;
    }
    return shown;
  }

  function errorOf(row: ListRowData, column: ListColumn): string[] {
    return errors.get(cellId(row, column)) ?? [];
  }

  function clearError(row: ListRowData, column: ListColumn) {
    errors.delete(cellId(row, column));
  }

  async function save(row: ListRowData, column: ListColumn, value: unknown) {
    const previous = valueOf(row, column);
    const id = cellId(row, column);
    errors.delete(id);
    if (isSameValue(value, previous)) return;
    pending.set(id, { value, base: row[column.fieldname] });
    try {
      await options.saveCell()?.({ row, column, value, previous });
      if (!Object.is(row[column.fieldname], pending.get(id)?.base))
        pending.delete(id);
    } catch (error) {
      if (pending.get(id)?.value === value) pending.delete(id);
      errors.set(id, messagesOf(error));
    }
  }

  return { cellId, valueOf, shownRow, errorOf, clearError, save };
}

function isSameValue(a: unknown, b: unknown): boolean {
  return Object.is(a, b) || (isBlank(a) && isBlank(b));
}

function isBlank(value: unknown): boolean {
  return value == null || value === "";
}

function messagesOf(error: unknown): string[] {
  const { messages, message } = (error ?? {}) as {
    messages?: unknown;
    message?: unknown;
  };
  if (Array.isArray(messages) && messages.length) return messages.map(String);
  if (message) return [String(message)];
  return [error ? String(error) : __("Could not save")];
}
