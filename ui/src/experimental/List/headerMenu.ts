import type { ActionMenuGroup, ActionMenuItem } from "../../components/ActionMenu/types";
import type { Sort } from "../../components/SortBy/types";
import { translate as __ } from "../../utils/translate";
import { directionFor } from "./headerSort";
import type { ColumnSide, HeaderMenuEvent, ListColumn } from "./types";

/** What a header menu reads from its List and does through it. */
export interface HeaderMenuHost {
  sort: { value: Sort[] };
  isSortable: boolean;
  columnCount: number;
  canGroup: (fieldname: string) => boolean;
  hasInsertableColumns: boolean;
  /** The host listens to the event, so the row that emits it shows. */
  listensTo: (event: HeaderMenuEvent) => boolean;
  emit: (event: HeaderMenuEvent, payload: { fieldname: string; direction?: ColumnSide }) => void;
  resetColumn: (column: ListColumn) => void;
  /** Opens Insert column's field picker beside the menu row in focus. */
  openPicker: (column: ListColumn, side: ColumnSide) => void;
}

/** A header cell's right-click menu: sort · filter, group · insert · move · width, hide. */
export function headerMenuGroups(
  column: ListColumn,
  index: number,
  host: HeaderMenuHost
): ActionMenuGroup[] {
  return [
    sortItems(column, host),
    filterItems(column, host),
    insertItems(column, host),
    moveItems(column, index, host),
    layoutItems(column, host),
  ].map((items) => ({ items }));
}

function sortItems(column: ListColumn, host: HeaderMenuHost): ActionMenuItem[] {
  if (!host.isSortable || column.sortable === false) return [];
  const { fieldname } = column;
  const direction = directionFor(host.sort.value, fieldname);
  const sortBy = (next: Sort["direction"]) => () => {
    host.sort.value = [{ fieldname, direction: next }];
  };
  const items: ActionMenuItem[] = [
    {
      label: __("Sort ascending"),
      icon: "lucide-arrow-up",
      checked: direction === "asc",
      onClick: sortBy("asc"),
    },
    {
      label: __("Sort descending"),
      icon: "lucide-arrow-down",
      checked: direction === "desc",
      onClick: sortBy("desc"),
    },
  ];
  if (direction) {
    items.push({
      label: __("Remove sort"),
      icon: "lucide-x",
      onClick: () => {
        host.sort.value = host.sort.value.filter((entry) => entry.fieldname !== fieldname);
      },
    });
  }
  return items;
}

function filterItems(column: ListColumn, host: HeaderMenuHost): ActionMenuItem[] {
  const { fieldname, label } = column;
  const items: ActionMenuItem[] = [];
  if (host.listensTo("column-filter")) {
    items.push({
      label: __("Filter by {0}", [label]),
      icon: "lucide-list-filter",
      onClick: () => host.emit("column-filter", { fieldname }),
    });
  }
  if (host.listensTo("column-group-by") && host.canGroup(fieldname)) {
    items.push({
      label: __("Group by {0}", [label]),
      icon: "lucide-folder",
      onClick: () => host.emit("column-group-by", { fieldname }),
    });
  }
  return items;
}

function insertItems(column: ListColumn, host: HeaderMenuHost): ActionMenuItem[] {
  if (!host.listensTo("column-insert")) return [];
  const insert = (side: ColumnSide, label: string, icon: string): ActionMenuItem => ({
    label,
    icon,
    disabled: !host.hasInsertableColumns,
    keepOpen: true,
    onClick: () => host.openPicker(column, side),
  });
  return [
    insert("left", __("Insert column left"), "lucide-columns-2-plus-left"),
    insert("right", __("Insert column right"), "lucide-columns-2-plus-right"),
  ];
}

function moveItems(column: ListColumn, index: number, host: HeaderMenuHost): ActionMenuItem[] {
  if (!host.listensTo("column-move")) return [];
  const { fieldname } = column;
  return [
    {
      label: __("Move left"),
      icon: "lucide-arrow-left",
      disabled: index === 0,
      onClick: () => host.emit("column-move", { fieldname, direction: "left" }),
    },
    {
      label: __("Move right"),
      icon: "lucide-arrow-right",
      disabled: index === host.columnCount - 1,
      onClick: () => host.emit("column-move", { fieldname, direction: "right" }),
    },
  ];
}

function layoutItems(column: ListColumn, host: HeaderMenuHost): ActionMenuItem[] {
  const items: ActionMenuItem[] = [];
  if (column.width && column.resizable !== false) {
    items.push({
      label: __("Reset width"),
      icon: "lucide-rotate-ccw",
      onClick: () => host.resetColumn(column),
    });
  }
  if (host.listensTo("column-hide")) {
    items.push({
      label: __("Hide column"),
      icon: "lucide-eye-off",
      onClick: () => host.emit("column-hide", { fieldname: column.fieldname }),
    });
  }
  return items;
}
