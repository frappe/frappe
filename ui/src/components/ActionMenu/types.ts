export interface ActionMenuItem {
  label: string;
  /** A `lucide-*` icon class. */
  icon?: string;
  /** Muted text at the end of the row, such as a time. */
  suffix?: string;
  /** The item's key as a frappe-ui `KeyboardShortcut` combo, such as `E` or `Mod+Backspace`, muted at the end of the row. */
  shortcut?: string;
  disabled?: boolean;
  /** `red` for a destructive item, such as Delete. */
  theme?: "red";
  /** A check at the end of the row, for the option now in effect. Shown over `shortcut` and `suffix`. */
  checked?: boolean;
  /** The menu stays open after the pick, as when the item opens a picker beside its row. */
  keepOpen?: boolean;
  /** A submenu: the row opens these items beside it and has no click of its own. Computer menus only; ActionMenu's phone sheet lists top-level items. */
  items?: ActionMenuItem[];
  onClick?: () => void;
}

export interface ActionMenuGroup {
  /** Drawn above the group's items; omit for none. */
  label?: string;
  items: ActionMenuItem[];
}
