import { computed, watch } from "vue";
import type { Ref } from "vue";

/** A row's place in the viewport's scroll coordinates, in px. */
export interface RowBox {
  top: number;
  height: number;
}

export interface UseKeyboardRowOptions {
  /** The row keys, in the order the keyboard row moves through them. */
  keys: () => string[];
  /** False (as on a phone): no keyboard row is drawn and every call does nothing. */
  enabled: () => boolean;
  /** The element that scrolls the rows. */
  viewport: () => HTMLElement | null;
  /** The row at `index`; it may not be mounted, as with virtual rows. */
  rowBox: (index: number) => RowBox | null;
  /** The px a sticky header covers at the viewport's top. */
  stickyTop: () => number;
  /** The keyboard row is drawn; with virtual rows it may not be. Without it, every row is drawn. */
  isMounted?: () => boolean;
  /** Opens the row as a click on it does; `newTab` opens its link in a new tab. */
  open: (key: string, options: { newTab: boolean }) => void;
}

/**
 * The row the keys act on, for a host that binds the keys: `move` steps it and
 * scrolls it into view, `open` opens it. The row goes when its key leaves the rows.
 */
export function useKeyboardRow(
  keyboardRow: Ref<string | null>,
  options: UseKeyboardRowOptions
) {
  const index = computed(() =>
    keyboardRow.value == null ? -1 : options.keys().indexOf(keyboardRow.value)
  );

  watch(
    () => keyboardRow.value != null && index.value < 0,
    (isGone) => isGone && (keyboardRow.value = null)
  );

  function isKeyboardRow(key: string) {
    return options.enabled() && keyboardRow.value === key;
  }

  /** One row down (1) or up (-1), stopping at both ends; with none, the first or last row in view. */
  function move(delta: 1 | -1) {
    const keys = options.keys();
    if (!options.enabled() || !keys.length) return;
    const next =
      index.value < 0
        ? getStartIndex(delta, keys.length)
        : Math.min(Math.max(index.value + delta, 0), keys.length - 1);
    keyboardRow.value = keys[next];
    scrollToRow(next);
  }

  /** Opens the keyboard row; one that is not drawn is first scrolled into view and drawn. */
  async function open({ newTab = false }: { newTab?: boolean } = {}) {
    if (!options.enabled() || index.value < 0) return;
    const key = keyboardRow.value as string;
    if (!newTab && options.isMounted?.() === false) {
      scrollToRow(index.value);
      // the scroll event, and the rows drawn on it, come before the next frame
      await new Promise((resolve) => requestAnimationFrame(resolve));
    }
    options.open(key, { newTab });
  }

  function getStartIndex(delta: 1 | -1, count: number) {
    const view = getView();
    if (!view) return delta > 0 ? 0 : count - 1;
    if (delta > 0) {
      const first = findFirst(count, (box) => box.top >= view.top);
      return Math.min(first, count - 1);
    }
    const pastEnd = findFirst(count, (box) => box.top + box.height > view.bottom);
    return Math.max(pastEnd - 1, 0);
  }

  // the rows' tops only grow with the index, so a binary search finds the edge
  function findFirst(count: number, isPast: (box: RowBox) => boolean) {
    let low = 0;
    let high = count;
    while (low < high) {
      const middle = (low + high) >> 1;
      const box = options.rowBox(middle);
      if (box && isPast(box)) high = middle;
      else low = middle + 1;
    }
    return low;
  }

  // the least scroll that shows the whole row clear of the sticky header
  function scrollToRow(rowIndex: number) {
    const viewport = options.viewport();
    const view = getView();
    const box = options.rowBox(rowIndex);
    if (!viewport || !view || !box) return;
    if (box.top < view.top) viewport.scrollTop -= view.top - box.top;
    else if (box.top + box.height > view.bottom) {
      viewport.scrollTop += box.top + box.height - view.bottom;
    }
  }

  // the part of the scroll content the rows show in: below the sticky header,
  // inside the viewport's scroll-padding (a host's floating bar sets it)
  function getView() {
    const viewport = options.viewport();
    if (!viewport) return null;
    const style = getComputedStyle(viewport);
    const top = viewport.scrollTop + options.stickyTop() + (parseFloat(style.scrollPaddingTop) || 0);
    const bottom =
      viewport.scrollTop + viewport.clientHeight - (parseFloat(style.scrollPaddingBottom) || 0);
    return { top, bottom };
  }

  return { index, isKeyboardRow, move, open };
}
