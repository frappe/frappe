import { useEventListener } from "@vueuse/core";
import { nextTick, ref, shallowRef } from "vue";
import type { Ref } from "vue";
import { planPaste, parseBlock } from "../../components/Grid/pasteBlock";
import { cursorKeyAction, editorKeyAction } from "./cellKeys";
import type { CellKeyAction, Step } from "./cellKeys";
import type { ListColumn, ListProps, ListRowData } from "./types";
import type { useCellSave } from "./useCellSave";

/** Fieldtypes that change on one click, with no editor: a checkbox and the stars. */
export const INLINE_FIELDTYPES = ["Check", "Rating"];

/** Fieldtypes whose editor is a text box, so typing on the selected cell replaces its value. */
const TYPED_FIELDTYPES = [
  "Data",
  "Int",
  "Float",
  "Currency",
  "Percent",
  "Small Text",
  "Text",
  "Long Text",
  "Phone",
];

const EDITOR_FOCUS =
  'input:not([type="hidden"]), textarea, [contenteditable="true"], [data-slot="trigger"], button';

/** Content teleported out of the cell, such as a picker's list, still counts as inside the editor. */
const PORTAL_SELECTOR = "[data-reka-popper-content-wrapper], [role='dialog']";

interface CellAt {
  key: string;
  fieldname: string;
}

interface Located {
  row: ListRowData;
  column: ListColumn;
  rowIndex: number;
  columnIndex: number;
}

/** The cell cursor and its one open editor: which cell is selected, what keys and clicks do to it. */
export function useCellEditing(options: {
  rows: Ref<ListRowData[]>;
  columns: Ref<ListColumn[]>;
  rowKey: () => string;
  enabled: () => boolean;
  canEditCell: () =>
    | ((row: ListRowData, column: ListColumn) => boolean)
    | undefined;
  parsePaste: () => ListProps["parsePaste"];
  cells: ReturnType<typeof useCellSave>;
  /** Brings a cell into the window and returns its element. */
  reveal: (rowIndex: number, id: string) => Promise<HTMLElement | null>;
  open: (row: ListRowData, event: MouseEvent | KeyboardEvent) => void;
}) {
  const { cells } = options;
  const cursor = ref<CellAt | null>(null);
  const editing = ref(false);
  const draft = shallowRef<unknown>();

  function keyOf(row: ListRowData) {
    return String(row[options.rowKey()]);
  }

  function fieldtypeOf(column: ListColumn) {
    return column.field?.fieldtype ?? "";
  }

  function isEditable(row: ListRowData, column: ListColumn): boolean {
    if (
      !options.enabled() ||
      !column.editable ||
      !column.field ||
      column.opensRow
    )
      return false;
    return options.canEditCell()?.(row, column) ?? true;
  }

  function isCursor(row: ListRowData, column: ListColumn) {
    const at = cursor.value;
    return Boolean(
      at && at.fieldname === column.fieldname && at.key === keyOf(row)
    );
  }

  function isEditing(row: ListRowData, column: ListColumn) {
    return editing.value && isCursor(row, column);
  }

  function locate(at: CellAt | null = cursor.value): Located | null {
    if (!at) return null;
    const rowIndex = options.rows.value.findIndex(
      (row) => keyOf(row) === at.key
    );
    const columnIndex = options.columns.value.findIndex(
      (c) => c.fieldname === at.fieldname
    );
    if (rowIndex < 0 || columnIndex < 0) return null;
    const row = options.rows.value[rowIndex];
    return {
      row,
      column: options.columns.value[columnIndex],
      rowIndex,
      columnIndex,
    };
  }

  async function focusCursor(): Promise<HTMLElement | null> {
    const at = locate();
    if (!at) return null;
    const element = await options.reveal(
      at.rowIndex,
      cells.cellId(at.row, at.column)
    );
    element?.focus({ preventScroll: true });
    return element;
  }

  function select(row: ListRowData, column: ListColumn) {
    if (editing.value && !isCursor(row, column)) commit();
    cursor.value = { key: keyOf(row), fieldname: column.fieldname };
    focusCursor();
  }

  function move([rows, columns]: Step): boolean {
    const at = locate();
    if (!at) return false;
    const rowIndex = clamp(at.rowIndex + rows, options.rows.value.length);
    const columnIndex = clamp(
      at.columnIndex + columns,
      options.columns.value.length
    );
    if (rowIndex === at.rowIndex && columnIndex === at.columnIndex)
      return false;
    select(options.rows.value[rowIndex], options.columns.value[columnIndex]);
    return true;
  }

  async function startEdit(
    row: ListRowData,
    column: ListColumn,
    typed?: string
  ) {
    if (
      !isEditable(row, column) ||
      INLINE_FIELDTYPES.includes(fieldtypeOf(column))
    )
      return;
    cursor.value = { key: keyOf(row), fieldname: column.fieldname };
    cells.clearError(row, column);
    draft.value = typed ?? cells.valueOf(row, column);
    editing.value = true;
    await nextTick();
    const element = await options.reveal(
      locate()?.rowIndex ?? 0,
      cells.cellId(row, column)
    );
    focusEditor(element, typed !== undefined);
  }

  /** Saves the open editor's value and closes it; with a step, the cursor moves on. */
  function commit(value: unknown = draft.value, step?: Step) {
    const at = editing.value ? locate() : null;
    editing.value = false;
    if (!at) return;
    cells.save(at.row, at.column, value);
    if (!step || !move(step)) focusCursor();
  }

  function cancel() {
    editing.value = false;
    focusCursor();
  }

  function toggle(row: ListRowData, column: ListColumn) {
    if (fieldtypeOf(column) !== "Check" || !isEditable(row, column)) return;
    cells.save(row, column, cells.valueOf(row, column) ? 0 : 1);
  }

  function clear(row: ListRowData, column: ListColumn) {
    if (!isEditable(row, column)) return;
    cells.save(row, column, fieldtypeOf(column) === "Check" ? 0 : null);
  }

  function activate(at: Located, event: KeyboardEvent) {
    if (at.column.opensRow) return options.open(at.row, event);
    if (fieldtypeOf(at.column) === "Check") return toggle(at.row, at.column);
    startEdit(at.row, at.column);
  }

  function onCellClick(
    row: ListRowData,
    column: ListColumn,
    event: MouseEvent
  ) {
    if (
      event.button !== 0 ||
      event.metaKey ||
      event.ctrlKey ||
      event.shiftKey ||
      event.altKey
    ) {
      return;
    }
    if (column.opensRow) {
      if (editing.value) commit();
      return options.open(row, event);
    }
    event.preventDefault();
    if (isEditing(row, column)) return;
    const wasCursor = isCursor(row, column);
    select(row, column);
    if (fieldtypeOf(column) === "Check") toggle(row, column);
    else if (wasCursor) startEdit(row, column);
  }

  function onCellDoubleClick(row: ListRowData, column: ListColumn) {
    if (!isEditing(row, column)) startEdit(row, column);
  }

  /** The cursor, when the event comes from its cell: keys elsewhere in the list are not its own. */
  function cursorFor(event: Event): Located | null {
    const at = locate();
    const cell = (event.target as Element | null)?.closest?.<HTMLElement>(
      "[data-list-cell]"
    );
    if (!at || cell?.dataset.listCell !== cells.cellId(at.row, at.column))
      return null;
    return at;
  }

  function onKeydown(event: KeyboardEvent) {
    const at = cursorFor(event);
    if (!at) return;
    const action = editing.value
      ? editorKeyAction(event)
      : cursorKeyAction(event);
    if (action && runKey(action, at, event)) event.preventDefault();
  }

  /** Runs a key's action; false leaves the key to the browser. */
  function runKey(
    action: CellKeyAction,
    at: Located,
    event: KeyboardEvent
  ): boolean {
    switch (action.type) {
      case "move":
        return move(action.step);
      case "activate":
        activate(at, event);
        return true;
      case "toggle":
        toggle(at.row, at.column);
        return fieldtypeOf(at.column) === "Check";
      case "clear":
        clear(at.row, at.column);
        return true;
      case "leave":
        cursor.value = null;
        return true;
      case "type":
        if (!TYPED_FIELDTYPES.includes(fieldtypeOf(at.column))) return false;
        startEdit(at.row, at.column, action.text);
        return isEditable(at.row, at.column);
      case "cancel":
        cancel();
        return true;
      case "commit":
        commit(draft.value, action.step);
        return true;
    }
  }

  function onCopy(event: ClipboardEvent) {
    const at = editing.value ? null : cursorFor(event);
    if (!at || !event.clipboardData) return;
    event.clipboardData.setData(
      "text/plain",
      valueText(cells.valueOf(at.row, at.column))
    );
    event.preventDefault();
  }

  /** A pasted block fills cells right and down from the cursor, as in the grid; read-only ones keep theirs. */
  function onPaste(event: ClipboardEvent) {
    const at = editing.value ? null : cursorFor(event);
    const text = event.clipboardData?.getData("text/plain");
    if (!at || !text) return;
    event.preventDefault();
    const { writes } = planPaste(parseBlock(text), {
      rowIndex: at.rowIndex,
      columnIndex: at.columnIndex,
      rowCount: options.rows.value.length,
      columns: options.columns.value,
      canAddRows: false,
    });
    for (const write of writes) {
      pasteCell(
        options.rows.value[write.rowIndex],
        options.columns.value[write.columnIndex],
        write.text
      );
    }
  }

  function pasteCell(row: ListRowData, column: ListColumn, text: string) {
    if (
      !isEditable(row, column) ||
      INLINE_FIELDTYPES.includes(fieldtypeOf(column))
    )
      return;
    const parse = options.parsePaste();
    const parsed = parse ? parse(row, column, text) : { value: text };
    if (parsed) cells.save(row, column, parsed.value);
  }

  // A press outside the open editor and its picker saves the editor.
  useEventListener(
    () => (editing.value ? document : null),
    "pointerdown",
    (event: PointerEvent) => {
      const target = event.target as Element | null;
      const at = locate();
      if (!at || target?.closest(PORTAL_SELECTOR)) return;
      const id = cells.cellId(at.row, at.column);
      if (target?.closest(`[data-list-cell="${CSS.escape(id)}"]`)) return;
      commit();
    },
    { capture: true }
  );

  return {
    cursor,
    draft,
    isEditable,
    isCursor,
    isEditing,
    locate,
    select,
    commit,
    cancel,
    onCellClick,
    onCellDoubleClick,
    onKeydown,
    onCopy,
    onPaste,
  };
}

/** A cell value as text: a Link-like object shows its label. */
export function valueText(value: unknown): string {
  if (value && typeof value === "object") {
    return String((value as { label?: unknown }).label ?? "");
  }
  return value == null ? "" : String(value);
}

function clamp(index: number, length: number) {
  return Math.max(0, Math.min(length - 1, index));
}

function focusEditor(cell: HTMLElement | null, caretAtEnd: boolean) {
  const control = cell?.querySelector<HTMLElement>(EDITOR_FOCUS);
  control?.focus({ preventScroll: true });
  if (
    !caretAtEnd ||
    !(
      control instanceof HTMLInputElement ||
      control instanceof HTMLTextAreaElement
    )
  ) {
    return;
  }
  const end = control.value.length;
  try {
    control.setSelectionRange(end, end);
  } catch {
    // A number or date input has no caret to place.
  }
}
