import type { RouteLocationRaw } from "vue-router";
import type { Column } from "../../components/ColumnSettings/types";

/** A shown column: the Column Settings shape plus the alignment a host derives from Meta. */
export interface ListColumn extends Column {
  align?: "left" | "right";
  /** false draws a plain header with no sort, in a sortable List. */
  sortable?: boolean;
  /** false keeps its width: no drag-resize handle. */
  resizable?: boolean;
  /** false: no header menu and no drag-to-reorder, as for a filler or row-actions column. */
  menu?: boolean;
}

export type ListRowData = Record<string, unknown>;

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
  /** The columns the header menu's Insert column offers: fields not shown now. */
  insertableColumns?: Column[];
  /** The columns the header menu offers Group by on. */
  groupByFieldnames?: string[];
  /** The columns the header menu offers Filter by on; unset offers it on every column. */
  filterableFieldnames?: string[];
  /** The column the list is grouped by: its Group by row has a check. */
  groupedFieldname?: string;
}

export type ColumnSide = "left" | "right";

/** The header menu's events the host handles; a menu row shows only when the host listens. */
export type HeaderMenuEvent =
  | "column-filter"
  | "column-group-by"
  | "column-insert"
  | "column-move"
  | "column-hide";

/** Insert column: `field` goes on `side` of the column `fieldname`. */
export interface ColumnInsert {
  fieldname: string;
  side: ColumnSide;
  field: Column;
}

/** Move a column, from the menu's Move left/right or a header drag: `fieldname` now sits
 *  just before the column `before`, or last when `before` is null. Both name columns with a
 *  menu; the host keeps its width. */
export interface ColumnMove {
  fieldname: string;
  before: string | null;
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
