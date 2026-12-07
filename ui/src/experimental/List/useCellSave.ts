import { reactive } from "vue";
import { translate as __ } from "../../utils/translate";
import type { CellChange, ListColumn, ListRowData } from "./types";

interface Pending {
  value: unknown;
  /** The row's value once the cell's last save settled; a later host write to the row wins. */
  base: unknown;
  settled: boolean;
}

/**
 * The save side of cell editing: a cell shows its new value while it saves, and a failed
 * save shows its message on the cell while the old value comes back. Rows stay the host's.
 * Saves to one cell run one after another, and only the cell's latest save settles its state.
 */
export function useCellSave(options: {
  rowKey: () => string;
  saveCell: () => ((change: CellChange) => unknown) | undefined;
}) {
  const pending = reactive(new Map<string, Pending>());
  const errors = reactive(new Map<string, string[]>());
  const queues = new Map<string, Promise<unknown>>();
  const latest = new Map<string, number>();
  let sequence = 0;

  /** A fieldname has no colon, so the id stays unique whatever the row key holds. */
  function cellId(row: ListRowData, column: ListColumn): string {
    return `${column.fieldname}:${String(row[options.rowKey()])}`;
  }

  function valueOf(row: ListRowData, column: ListColumn): unknown {
    const entry = pending.get(cellId(row, column));
    const stored = row[column.fieldname];
    if (!entry) return stored;
    return !entry.settled || Object.is(stored, entry.base)
      ? entry.value
      : stored;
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
    if (isSameValue(value, previous)) return;
    const id = cellId(row, column);
    const turn = ++sequence;
    latest.set(id, turn);
    pending.set(id, { value, base: undefined, settled: false });
    // Wait for the cell's earlier saves, so the host gets them in order.
    let before: unknown;
    const run = (queues.get(id) ?? Promise.resolve()).then(() => {
      before = row[column.fieldname];
      return options.saveCell()?.({ row, column, value, previous });
    });
    const queued = run.catch(() => undefined);
    queues.set(id, queued);
    try {
      await run;
      if (latest.get(id) === turn) settle(id, row, column, value, before);
    } catch (error) {
      if (latest.get(id) !== turn) return;
      pending.delete(id);
      errors.set(id, messagesOf(error));
    } finally {
      if (queues.get(id) === queued) queues.delete(id);
    }
  }

  // A row the host wrote wins; a row it left alone shows the saved value until the row changes.
  function settle(
    id: string,
    row: ListRowData,
    column: ListColumn,
    value: unknown,
    before: unknown
  ) {
    errors.delete(id);
    const stored = row[column.fieldname];
    if (!Object.is(stored, before)) pending.delete(id);
    else pending.set(id, { value, base: stored, settled: true });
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
