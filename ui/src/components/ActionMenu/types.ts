export interface ActionMenuItem {
  label: string;
  /** A `lucide-*` icon class. */
  icon?: string;
  /** Muted text at the end of the row, such as a time. */
  suffix?: string;
  disabled?: boolean;
  /** `red` for a destructive item, such as Delete. */
  theme?: "red";
  /** A check at the end of the row, for the option now in effect. */
  checked?: boolean;
  /** The menu stays open after the pick, as when the item opens a picker beside its row. */
  keepOpen?: boolean;
  onClick: () => void;
}

export interface ActionMenuGroup {
  /** Drawn above the group's items; omit for none. */
  label?: string;
  items: ActionMenuItem[];
}
