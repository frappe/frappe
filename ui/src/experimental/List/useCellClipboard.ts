import { parsePastedText } from "../../components/Fields/parseText";
import { planPaste, parseBlock } from "../../components/Grid/pasteBlock";
import type { Ref } from "vue";
import type { ListColumn, ListProps, ListRowData } from "./types";
import type { useCellEditing } from "./useCellEditing";
import { valueText } from "./useCellEditing";
import type { useCellSave } from "./useCellSave";

/** Copy and paste on the selected cell, as in the grid: a pasted block fills cells right and down. */
export function useCellClipboard(options: {
  rows: Ref<ListRowData[]>;
  columns: Ref<ListColumn[]>;
  parsePaste: () => ListProps["parsePaste"];
  cells: ReturnType<typeof useCellSave>;
  editing: ReturnType<typeof useCellEditing>;
}) {
  const { cells, editing } = options;

  function selectedFor(event: ClipboardEvent) {
    return editing.isOpen.value ? null : editing.cursorFor(event);
  }

  function onCopy(event: ClipboardEvent) {
    const at = selectedFor(event);
    // Text the reader selected inside the cell is theirs to copy.
    if (!at || !event.clipboardData || window.getSelection()?.toString())
      return;
    event.clipboardData.setData(
      "text/plain",
      valueText(cells.valueOf(at.row, at.column))
    );
    event.preventDefault();
  }

  function onPaste(event: ClipboardEvent) {
    const at = selectedFor(event);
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
      const row = options.rows.value[write.rowIndex];
      pasteCell(row, options.columns.value[write.columnIndex], write.text);
    }
  }

  // Read-only cells keep their value; without `parsePaste`, the text is read as the fieldtype reads it.
  function pasteCell(row: ListRowData, column: ListColumn, text: string) {
    if (!editing.isEditable(row, column)) return;
    const parse = options.parsePaste();
    const fieldtype = column.field?.fieldtype ?? "";
    const parsed = parse
      ? parse(row, column, text)
      : { value: parsePastedText(fieldtype, text, column.field?.options) };
    if (parsed) cells.save(row, column, parsed.value);
  }

  return { onCopy, onPaste };
}
