import { useEventListener } from "@vueuse/core";
import { computed, nextTick, ref, shallowRef, watch } from "vue";
import type { Ref } from "vue";
import { parseNumberText } from "../../components/Fields/parseText";
import { cursorKeyAction, editorKeyAction } from "./cellKeys";
import type { CellKeyAction, Step } from "./cellKeys";
import type { ListColumn, ListRowData } from "./types";
import type { useCellSave } from "./useCellSave";

/** Fieldtypes that change on one click, with no editor: a checkbox and the stars. */
export const INLINE_FIELDTYPES = ["Check", "Rating"];

/** Fieldtypes whose editor is a text box, so a key typed on the selected cell becomes its value.
 *  Any other editor gets the key replayed into its control: a picker's search or a date's text. */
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

/** Typed text in these is saved as a number, as NumberField saves it; empty stays empty. */
const NUMBER_FIELDTYPES = ["Int", "Long Int", "Float", "Currency", "Percent"];

const EDITOR_FOCUS =
  'input:not([type="hidden"]), textarea, [contenteditable="true"], [data-slot="trigger"], button';

/** Content teleported out of the cell, such as a picker's list, still counts as inside the editor. */
const PORTAL_SELECTOR =
  "[data-reka-popper-content-wrapper], [role='dialog'], [role='listbox']";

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
  cells: ReturnType<typeof useCellSave>;
  /** Brings a cell into the window and returns its element. */
  reveal: (rowIndex: number, id: string) => Promise<HTMLElement | null>;
  open: (row: ListRowData, event: MouseEvent | KeyboardEvent) => void;
}) {
  const { cells } = options;
  const cursor = ref<CellAt | null>(null);
  const editing = ref(false);
  const draft = shallowRef<unknown>();
  let pressed: { id: string; wasCursor: boolean } | null = null;

  function keyOf(row: ListRowData) {
    return String(row[options.rowKey()]);
  }

  function fieldtypeOf(column: ListColumn) {
    return column.field?.fieldtype ?? "";
  }

  function isEditable(row: ListRowData, column: ListColumn): boolean {
    if (!options.enabled() || !column.editable || !column.field) return false;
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

  /** The selected cell's id, the one cell the list's Tab stop lands on. */
  const cursorId = computed(() => {
    const at = locate();
    return at ? cells.cellId(at.row, at.column) : null;
  });

  // A refresh that drops the selected row or hides its column ends the selection and its editor.
  watch(cursorId, (id) => {
    if (id || !cursor.value) return;
    editing.value = false;
    cursor.value = null;
  });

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
    const seeds =
      typed !== undefined && TYPED_FIELDTYPES.includes(fieldtypeOf(column));
    draft.value = seeds ? typed : cells.valueOf(row, column);
    editing.value = true;
    await nextTick();
    const element = await options.reveal(
      locate()?.rowIndex ?? 0,
      cells.cellId(row, column)
    );
    focusEditor(element, seeds);
    if (typed !== undefined && !seeds) await replayTyped(typed);
  }

  /** Saves the open editor's value and closes it; with a step, the cursor moves on. */
  function commit(value: unknown = editorValue(), step?: Step) {
    const at = editing.value ? locate() : null;
    editing.value = false;
    if (!at) return;
    cells.save(at.row, at.column, typedValue(at.column, value));
    if (!step || !move(step)) focusCursor();
  }

  /** The open editor's value; a number's text is read as typed, as its control saves empty as 0. */
  function editorValue(): unknown {
    const at = locate();
    if (!at || !NUMBER_FIELDTYPES.includes(fieldtypeOf(at.column)))
      return draft.value;
    const selector = `[data-list-cell="${CSS.escape(
      cells.cellId(at.row, at.column)
    )}"] input`;
    const input = document.querySelector<HTMLInputElement>(selector);
    return input ? input.value : draft.value;
  }

  function typedValue(column: ListColumn, value: unknown): unknown {
    const fieldtype = fieldtypeOf(column);
    if (!NUMBER_FIELDTYPES.includes(fieldtype) || typeof value !== "string")
      return value;
    return value.trim() === "" ? "" : parseNumberText(fieldtype, value);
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

  function activate(at: Located) {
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
    // A press focuses the cell, and focus selects it, so read the selection the press found.
    const wasCursor =
      pressed?.id === cells.cellId(row, column)
        ? pressed.wasCursor
        : isCursor(row, column);
    pressed = null;
    select(row, column);
    if (fieldtypeOf(column) === "Check") toggle(row, column);
    else if (wasCursor) startEdit(row, column);
  }

  function onCellDoubleClick(row: ListRowData, column: ListColumn) {
    if (!isEditing(row, column)) startEdit(row, column);
  }

  /** Tab into the list lands on a cell; with nothing selected, that cell takes the cursor. */
  /** Notes whether a pressed cell was already selected, before its focus can select it. */
  function onCellPress(row: ListRowData, column: ListColumn) {
    pressed = {
      id: cells.cellId(row, column),
      wasCursor: isCursor(row, column),
    };
  }

  function onCellFocus(row: ListRowData, column: ListColumn) {
    // A press decides for itself: a title press opens the row, any other selects on click.
    if (pressed?.id === cells.cellId(row, column)) return;
    if (!cursor.value)
      cursor.value = { key: keyOf(row), fieldname: column.fieldname };
  }

  /** The cursor, when the event comes from its cell: keys elsewhere in the list are not its own. */
  function cursorFor(event: Event): Located | null {
    const at = locate();
    const target = event.target as HTMLElement | null;
    // The list body holds focus while the selected cell is scrolled out of the window.
    if (at && target?.hasAttribute?.("data-list-body")) return at;
    const cell = target?.closest?.<HTMLElement>("[data-list-cell]");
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
        activate(at);
        return true;
      case "open":
        options.open(at.row, event);
        return true;
      case "clear":
        clear(at.row, at.column);
        return true;
      case "leave":
        cursor.value = null;
        return true;
      case "type":
        return typeInto(at, action.text);
      case "cancel":
        cancel();
        return true;
      case "commit":
        commit(editorValue(), action.step);
        return true;
    }
  }

  /** A key typed on the selected cell: Space toggles a Check, any other cell starts an edit. */
  function typeInto(at: Located, text: string): boolean {
    if (!isEditable(at.row, at.column)) return false;
    if (fieldtypeOf(at.column) === "Check") {
      if (text === " ") toggle(at.row, at.column);
    } else startEdit(at.row, at.column, text);
    return true;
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
    cursorId,
    isOpen: editing,
    cursorFor,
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
    onCellFocus,
    onCellPress,
    onKeydown,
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

/** The key that opened a picker lands in whatever its control focused: a search box, a date's
 *  text, or a list that finds an option by its first letter. */
async function replayTyped(text: string) {
  await new Promise((resolve) => requestAnimationFrame(resolve));
  const target = document.activeElement;
  if (
    target instanceof HTMLInputElement ||
    target instanceof HTMLTextAreaElement
  ) {
    target.value = text;
    target.dispatchEvent(
      new InputEvent("input", { bubbles: true, data: text })
    );
  } else {
    target?.dispatchEvent(
      new KeyboardEvent("keydown", { key: text, bubbles: true })
    );
  }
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
