import { onScopeDispose, ref } from "vue";
import type { ListColumn } from "./types";

const DRAG_THRESHOLD = 4;
/** Half the column gap: where a drop line sits before the first or after the last column. */
const HALF_GAP = 4;
const LINE_WIDTH = 2;
/** A pointer this close to the list's left or right edge scrolls a wide list. */
const SCROLL_EDGE = 48;
const SCROLL_STEP = 12;

export interface ColumnDrag {
  fieldname: string;
  label: string;
  /** The pointer, in viewport pixels; the label follows it. */
  x: number;
  y: number;
  /** The drop line, in viewport pixels; null where the drop would not move the column. */
  line: { left: number; top: number; height: number } | null;
}

interface Press {
  fieldname: string;
  label: string;
  startX: number;
  startY: number;
  started: boolean;
  cancelled: boolean;
}

/** Drag a header cell to reorder columns. A press becomes a drag past a few pixels, so a click
 *  still sorts; the drop reports the column and the one it now sits before (null: the end).
 *  Draggable cells carry `data-drag-column="<fieldname>"` under `header()`. */
export function useColumnDrag(options: {
  header: () => HTMLElement | null;
  viewport: () => HTMLElement | null;
  onDrop: (fieldname: string, before: string | null) => void;
}) {
  const drag = ref<ColumnDrag | null>(null);
  let press: Press | null = null;
  let before: string | null | undefined;
  let scrollDirection = 0;
  let frame = 0;

  function startDrag(column: ListColumn, event: PointerEvent) {
    if (event.button !== 0 || !event.isPrimary) return;
    press = {
      fieldname: column.fieldname,
      label: column.label,
      startX: event.clientX,
      startY: event.clientY,
      started: false,
      cancelled: false,
    };
    window.addEventListener("pointermove", onPointerMove);
    window.addEventListener("pointerup", onPointerUp);
    window.addEventListener("pointercancel", stop);
    window.addEventListener("keydown", onKeydown, true);
  }

  function onPointerMove(event: PointerEvent) {
    if (!press || press.cancelled) return;
    const moved = Math.hypot(event.clientX - press.startX, event.clientY - press.startY);
    if (!press.started && moved < DRAG_THRESHOLD) return;
    press.started = true;
    drag.value ??= { fieldname: press.fieldname, label: press.label, x: 0, y: 0, line: null };
    drag.value.x = event.clientX;
    drag.value.y = event.clientY;
    placeLine();
    scrollNearEdge();
  }

  function onPointerUp() {
    const dropped = press?.started && !press.cancelled ? press.fieldname : null;
    const target = before;
    if (press?.started) swallowNextClick();
    stop();
    if (dropped && target !== undefined) options.onDrop(dropped, target);
  }

  // Escape drops the drag; the press stays until release so that release does not sort.
  function onKeydown(event: KeyboardEvent) {
    if (event.key !== "Escape" || !press?.started || press.cancelled) return;
    event.preventDefault();
    event.stopPropagation();
    press.cancelled = true;
    clearDrag();
  }

  function placeLine() {
    const current = drag.value;
    const cells = draggableCells();
    const from = cells.findIndex((cell) => cell.dataset.dragColumn === current?.fieldname);
    if (!current || from < 0) return;
    const boxes = cells.map((cell) => cell.getBoundingClientRect());
    const slot = boxes.filter((box) => (box.left + box.right) / 2 < current.x).length;
    if (slot === from || slot === from + 1) {
      before = undefined;
      current.line = null;
      return;
    }
    before = cells[slot]?.dataset.dragColumn ?? null;
    current.line = lineAt(lineX(boxes, slot));
  }

  function lineX(boxes: DOMRect[], slot: number) {
    if (slot === 0) return boxes[0].left - HALF_GAP;
    if (slot === boxes.length) return boxes[slot - 1].right + HALF_GAP;
    return (boxes[slot - 1].right + boxes[slot].left) / 2;
  }

  function lineAt(x: number) {
    const header = options.header()?.getBoundingClientRect();
    const viewport = options.viewport()?.getBoundingClientRect();
    if (!header || !viewport || x < viewport.left || x > viewport.right) return null;
    return { left: x - LINE_WIDTH / 2, top: header.top, height: viewport.bottom - header.top };
  }

  function scrollNearEdge() {
    const viewport = options.viewport();
    const x = drag.value?.x;
    if (!viewport || x === undefined) return;
    const box = viewport.getBoundingClientRect();
    scrollDirection = x < box.left + SCROLL_EDGE ? -1 : x > box.right - SCROLL_EDGE ? 1 : 0;
    if (scrollDirection && !frame) frame = requestAnimationFrame(scrollStep);
  }

  function scrollStep() {
    frame = 0;
    const viewport = options.viewport();
    if (!viewport || !scrollDirection || !drag.value) return;
    viewport.scrollLeft += scrollDirection * SCROLL_STEP;
    placeLine();
    frame = requestAnimationFrame(scrollStep);
  }

  function draggableCells() {
    const header = options.header();
    return header ? [...header.querySelectorAll<HTMLElement>("[data-drag-column]")] : [];
  }

  function clearDrag() {
    drag.value = null;
    before = undefined;
    scrollDirection = 0;
    if (frame) cancelAnimationFrame(frame);
    frame = 0;
  }

  function stop() {
    clearDrag();
    press = null;
    window.removeEventListener("pointermove", onPointerMove);
    window.removeEventListener("pointerup", onPointerUp);
    window.removeEventListener("pointercancel", stop);
    window.removeEventListener("keydown", onKeydown, true);
  }

  onScopeDispose(stop);

  return { drag, startDrag };
}

// The click that ends a drag lands on the header's sort button; it must not sort.
function swallowNextClick() {
  const swallow = (event: Event) => {
    event.preventDefault();
    event.stopPropagation();
  };
  window.addEventListener("click", swallow, { capture: true, once: true });
  setTimeout(() => window.removeEventListener("click", swallow, { capture: true }));
}
