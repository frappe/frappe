import { watch } from "vue";
import type { Ref } from "vue";

/**
 * Keeps keyboard focus in the list while virtual scrolling or a re-sort unmounts the selected
 * cell: focus moves to the list body, and back to the cell once it renders again.
 */
export function useCellFocus(options: {
  body: Ref<HTMLElement | undefined>;
  cursorId: Ref<string | null>;
  editing: Ref<boolean>;
  /** The rows in the window; each change may have unmounted or remounted the selected cell. */
  rendered: () => unknown;
}) {
  let focused = false;

  function cellElement(id: string) {
    return options.body.value?.querySelector<HTMLElement>(
      `[data-list-cell="${CSS.escape(id)}"]`
    );
  }

  // A cell removed with focus leaves it on <body>; that is still the list's focus to keep.
  const listeners = {
    focusin: () => (focused = true),
    focusout: (event: FocusEvent) => {
      const left = event.target as Node;
      queueMicrotask(() => {
        if (!left.isConnected) return;
        focused = Boolean(options.body.value?.contains(document.activeElement));
      });
    },
  };

  function restore() {
    const id = options.cursorId.value;
    const body = options.body.value;
    if (!focused || !id || !body || options.editing.value) return;
    const active = document.activeElement;
    const lost = !active || active === document.body;
    const cell = cellElement(id);
    if (!cell && lost) body.focus({ preventScroll: true });
    else if (cell && (lost || active === body))
      cell.focus({ preventScroll: true });
  }

  watch(options.rendered, restore, { flush: "post" });

  return { listeners };
}
