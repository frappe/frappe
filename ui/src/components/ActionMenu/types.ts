export interface ActionMenuItem {
  label: string;
  /** A `lucide-*` icon class. */
  icon?: string;
  /** Muted text at the end of the row, such as a time. */
  suffix?: string;
  disabled?: boolean;
  /** `red` for a destructive item, such as Delete. */
  theme?: "red";
  onClick: () => void;
}

export interface ActionMenuGroup {
  /** Drawn above the group's items; omit for none. */
  label?: string;
  items: ActionMenuItem[];
}
