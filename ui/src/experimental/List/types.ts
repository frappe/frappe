import type { RouteLocationRaw } from "vue-router";
import type { Column } from "../../components/ColumnSettings/types";
import type { FieldMeta } from "../../components/Fields/types";

/** A shown column: the Column Settings shape plus what a host derives from Meta. */
export interface ListColumn extends Column {
  align?: "left" | "right";
  /** false draws a plain header with no sort, in a sortable List. */
  sortable?: boolean;
  /** false keeps its width: no drag-resize handle. */
  resizable?: boolean;
  /** The field the column shows; an editable column edits it with the field kit's control. */
  field?: FieldMeta;
  /** Its cells can be edited, in a list with `saveCell`; `field` names the control. */
  editable?: boolean;
  /** In an editable list, a click on its cell opens the row (emits `open`) instead of selecting it, as a title does. */
  opensRow?: boolean;
}

export type ListRowData = Record<string, unknown>;

/** One cell's new value, as `saveCell` receives it. */
export interface CellChange {
  row: ListRowData;
  column: ListColumn;
  value: unknown;
  previous: unknown;
}

/** The row a click on an `opensRow` cell or Ctrl/⌘+Enter opened; `preventDefault()` on `event` stops `rowLink`. */
export interface RowOpen {
  row: ListRowData;
  event: MouseEvent | KeyboardEvent;
}

/** A right-click on a cell the List leaves to the host; it has already called `preventDefault()`. */
export interface CellMenu {
  row: ListRowData;
  column: ListColumn;
  event: MouseEvent;
}

export interface ListProps {
  columns?: ListColumn[];
  rows?: ListRowData[];
  /** The row property that identifies it, for the selection and the render key. */
  rowKey?: string;
  loading?: boolean;
  /** Fixed row height in px; virtual rows need it. */
  rowHeight?: number;
  /** The route a row opens; with it, every row renders as a link. */
  rowLink?: (row: ListRowData) => RouteLocationRaw;
  /** Where the checkbox and the last cell's text land, as a CSS length; the row bleeds past it. */
  gutter?: string;
  /** The checkbox lane and the first column stay put when the list scrolls sideways. */
  stickyFirstColumn?: boolean;
  /**
   * Saves one edited cell; setting it makes the list's `editable` columns editable. The
   * cell shows the new value until it settles. A rejection's `message` (or `messages`)
   * shows on the cell and the old value comes back. Write the saved value into `rows`.
   */
  saveCell?: (change: CellChange) => unknown;
  /** Whether a row's cell in an `editable` column can be edited, such as by permission. */
  canEditCell?: (row: ListRowData, column: ListColumn) => boolean;
  /** The value a pasted cell saves, or `null` to leave it; without it, the pasted text. */
  parsePaste?: (
    row: ListRowData,
    column: ListColumn,
    text: string
  ) => { value: unknown } | null;
}

/** A drag-resize result: the column and the fixed width it now has. */
export interface ColumnResize {
  fieldname: string;
  width: string;
}

export interface BulkAction {
  label: string;
  theme?: "gray" | "blue" | "green" | "red";
  onClick: (selection: string[]) => void;
}
