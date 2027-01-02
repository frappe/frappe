import { KeyboardShortcut, type DropdownOption } from "frappe-ui";
import { h } from "vue";
import type { ActionMenuGroup, ActionMenuItem } from "./types";

/** The groups as frappe-ui menu options, for its Dropdown and ContextMenu. */
export function menuOptions(groups: ActionMenuGroup[]) {
  return groups
    .filter((group) => group.items.length)
    .map((group) => ({
      group: group.label ?? "",
      hideLabel: !group.label,
      options: group.items.map(menuOption),
    }));
}

function menuOption(item: ActionMenuItem): DropdownOption {
  const option = {
    label: item.label,
    icon: item.icon,
    disabled: item.disabled,
    theme: item.theme,
  };
  if (item.items) return { ...option, submenu: item.items.map(menuOption) };
  return {
    ...option,
    onClick: (event: Event) => {
      if (item.keepOpen) event.preventDefault();
      item.onClick?.();
    },
    slots: suffixSlots(item),
  };
}

function suffixSlots(item: ActionMenuItem) {
  if (item.checked) {
    return {
      suffix: () =>
        h("span", { class: "lucide-check size-4 text-ink-gray-7", "aria-label": "Selected" }),
    };
  }
  if (item.shortcut) {
    return { suffix: () => h(KeyboardShortcut, { combo: item.shortcut }) };
  }
  if (item.suffix) {
    return { suffix: () => h("span", { class: "text-ink-gray-5" }, item.suffix) };
  }
  return undefined;
}

/** A right-click that the browser's own menu serves better: with Shift, on an editable field, inside text selected before it, or on a link the menu does not own. */
export function wantsNativeMenu(event: MouseEvent, hadSelection: boolean, ownsLinks = false) {
  if (event.shiftKey || hadSelection) return true;
  const target = event.target instanceof Element ? event.target : null;
  return !!target?.closest(ownsLinks ? EDITABLE_TARGETS : `a[href], ${EDITABLE_TARGETS}`);
}

const EDITABLE_TARGETS = "input, textarea, select, [contenteditable]:not([contenteditable='false'])";

/** `area` holds the page's current text selection. */
export function hasSelectionIn(area: Node) {
  const selection = window.getSelection();
  if (!selection || selection.isCollapsed || !selection.anchorNode) return false;
  return area.contains(selection.anchorNode);
}
