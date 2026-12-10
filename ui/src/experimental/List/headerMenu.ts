import type { ActionMenuGroup, ActionMenuItem } from "../../components/ActionMenu/types";
import type { Sort } from "../../components/SortBy/types";
import { translate as __ } from "../../utils/translate";
import { directionFor } from "./headerSort";
import type { ColumnMove, ColumnSide, HeaderMenuEvent, ListColumn } from "./types";

/** What a header menu reads from its List and does through it. */
export interface HeaderMenuHost {
  sort: { value: Sort[] };
  isSortable: boolean;
  /** The columns with a menu, in order: Move left and right step over these only. */
  fieldnames: string[];
  canFilter: (fieldname: string) => boolean;
  canGroup: (fieldname: string) => boolean;
  /** The column the list is grouped by: its Group by row has a check. */
  groupedFieldname?: string;
  hasInsertableColumns: boolean;
  /** The host listens to the event, so the row that emits it shows. */
  listensTo: (event: HeaderMenuEvent) => boolean;
  emit: (event: HeaderMenuEvent, payload: { fieldname: string } | ColumnMove) => void;
  resetColumn: (column: ListColumn) => void;
  /** Opens Insert column's field picker beside the menu row in focus. */
  openPicker: (column: ListColumn, side: ColumnSide) => void;
}

/** A header cell's right-click menu: sort · filter, group · insert · move · width, hide.
 *  None for a column with `menu: false`. */
export function headerMenuGroups(column: ListColumn, host: HeaderMenuHost): ActionMenuGroup[] {
  if (column.menu === false) return [];
  return [
    sortItems(column, host),
    filterItems(column, host),
    insertItems(column, host),
    moveItems(column, host),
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
  if (host.listensTo("column-filter") && host.canFilter(fieldname)) {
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
      checked: host.groupedFieldname === fieldname,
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

function moveItems(column: ListColumn, host: HeaderMenuHost): ActionMenuItem[] {
  if (!host.listensTo("column-move")) return [];
  const { fieldname } = column;
  const { fieldnames } = host;
  const index = fieldnames.indexOf(fieldname);
  const move = (before: string | null) => () =>
    host.emit("column-move", { fieldname, before });
  return [
    {
      label: __("Move left"),
      icon: "lucide-arrow-left",
      disabled: index <= 0,
      onClick: move(fieldnames[index - 1]),
    },
    {
      label: __("Move right"),
      icon: "lucide-arrow-right",
      disabled: index === fieldnames.length - 1,
      onClick: move(fieldnames[index + 2] ?? null),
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
