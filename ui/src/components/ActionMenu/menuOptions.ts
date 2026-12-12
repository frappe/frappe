import { h } from "vue";
import type { ActionMenuGroup, ActionMenuItem } from "./types";

/** The groups as frappe-ui menu options, for its Dropdown and ContextMenu. */
export function menuOptions(groups: ActionMenuGroup[]) {
  return groups
    .filter((group) => group.items.length)
    .map((group) => ({
      group: group.label ?? "",
      hideLabel: !group.label,
      options: group.items.map((item) => ({
        label: item.label,
        icon: item.icon,
        disabled: item.disabled,
        theme: item.theme,
        onClick: (event: Event) => {
          if (item.keepOpen) event.preventDefault();
          item.onClick();
        },
        slots: suffixSlots(item),
      })),
    }));
}

function suffixSlots(item: ActionMenuItem) {
  if (item.checked) {
    return {
      suffix: () =>
        h("span", { class: "lucide-check size-4 text-ink-gray-7", "aria-label": "Selected" }),
    };
  }
  if (item.suffix) {
    return { suffix: () => h("span", { class: "text-ink-gray-5" }, item.suffix) };
  }
  return undefined;
}

/** A right-click that the browser's own menu serves better: on a link or an editable field, or inside text selected before it. */
export function wantsNativeMenu(event: MouseEvent, hadSelection: boolean) {
  const target = event.target instanceof Element ? event.target : null;
  return hadSelection || !!target?.closest(NATIVE_MENU_TARGETS);
}

const NATIVE_MENU_TARGETS = "a[href], input, textarea, select, [contenteditable]:not([contenteditable='false'])";

/** `area` holds the page's current text selection. */
export function hasSelectionIn(area: Node) {
  const selection = window.getSelection();
  if (!selection || selection.isCollapsed || !selection.anchorNode) return false;
  return area.contains(selection.anchorNode);
}
