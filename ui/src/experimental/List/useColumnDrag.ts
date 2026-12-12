import { nextTick, onScopeDispose, ref } from "vue";
import type { ListColumn } from "./types";

const DRAG_THRESHOLD = 4;
/** A pointer this close to the list's left or right edge scrolls a wide list. */
const SCROLL_EDGE = 48;
const SCROLL_STEP = 12;
const SLIDE_MS = 150;
/** The slide back ends a frame after its transition, which starts at the next style pass. */
const SLIDE_BACK_MS = SLIDE_MS + 50;

export interface ColumnDrag {
  fieldname: string;
  label: string;
  /** The pointer, in viewport pixels; the label follows it. */
  x: number;
  y: number;
}

interface Press {
  fieldname: string;
  label: string;
  cell: Element | null;
  pointerId: number;
  startX: number;
  startY: number;
  started: boolean;
  cancelled: boolean;
}

/** A draggable column as the drag found it, in pixels from the header's left edge. */
interface Slot {
  fieldname: string;
  left: number;
  width: number;
}

/** Drag a header cell to reorder columns. A press becomes a drag past a few pixels, so a click
 *  still sorts; the drop reports the column and the one it now sits before (null: the end).
 *  Draggable cells carry `data-drag-column="<fieldname>"` under `header()`.
 *
 *  While a drag lasts the other columns slide to make room and the dragged one sits where it
 *  would land: the DOM order stays, and each header cell and row cell of a draggable column
 *  binds `columnStyle(fieldname)`, a translate by a CSS variable set on `viewport()`, so a slide
 *  writes one variable per column and re-renders no row. Shifts pack the draggable columns only,
 *  so columns without a drag (`menu: false`) belong after them. The host reorders its columns in
 *  `onDrop`; the shifts clear in the same render, and a host that keeps its order slides back. */
export function useColumnDrag(options: {
  header: () => HTMLElement | null;
  viewport: () => HTMLElement | null;
  onDrop: (fieldname: string, before: string | null) => void;
}) {
  const drag = ref<ColumnDrag | null>(null);
  /** The columns that take a shift; empty when no drag is on or sliding back. */
  const slidingFieldnames = ref<string[]>([]);
  let press: Press | null = null;
  let slots: Slot[] = [];
  let landing = -1;
  let before: string | null | undefined;
  let reducedMotion = false;
  let scrollDirection = 0;
  let frame = 0;
  let slideBackTimer = 0;

  function startDrag(column: ListColumn, event: PointerEvent) {
    if (event.button !== 0 || !event.isPrimary) return;
    endSlide();
    press = {
      fieldname: column.fieldname,
      label: column.label,
      cell: event.currentTarget as Element | null,
      pointerId: event.pointerId,
      startX: event.clientX,
      startY: event.clientY,
      started: false,
      cancelled: false,
    };
    window.addEventListener("pointermove", onPointerMove);
    window.addEventListener("pointerup", onPointerUp);
    window.addEventListener("pointercancel", onPointerCancel);
    window.addEventListener("keydown", onKeydown, true);
  }

  function onPointerMove(event: PointerEvent) {
    if (!press || press.cancelled) return;
    const moved = Math.hypot(event.clientX - press.startX, event.clientY - press.startY);
    if (!press.started && moved < DRAG_THRESHOLD) return;
    if (!press.started) {
      // The pressed cell keeps the pointer, so the headers it passes open no sort tooltip.
      press.cell?.setPointerCapture?.(press.pointerId);
      beginSlide(press);
      press.started = true;
    }
    drag.value ??= { fieldname: press.fieldname, label: press.label, x: 0, y: 0 };
    drag.value.x = event.clientX;
    drag.value.y = event.clientY;
    place();
    scrollNearEdge();
  }

  function onPointerUp() {
    const dropped = press?.started && !press.cancelled ? press.fieldname : null;
    const target = before;
    if (press?.started) swallowNextClick();
    stop();
    if (!dropped) return;
    if (target === undefined) return slideBack();
    const order = shownOrder();
    options.onDrop(dropped, target);
    void settle(order);
  }

  // The host's new order and the cleared shifts render before the next paint, so nothing
  // animates; a host that kept its order (rejected the move) gets the columns slid back.
  async function settle(order: string) {
    await nextTick();
    if (shownOrder() === order) slideBack();
    else endSlide();
  }

  function onPointerCancel() {
    const started = press?.started && !press.cancelled;
    stop();
    if (started) slideBack();
  }

  // Escape drops the drag; the press stays until release so that release does not sort.
  function onKeydown(event: KeyboardEvent) {
    if (event.key !== "Escape" || !press?.started || press.cancelled) return;
    event.preventDefault();
    event.stopPropagation();
    cancelDrag();
  }

  function cancelDrag() {
    if (press) press.cancelled = true;
    clearDrag();
    slideBack();
  }

  function beginSlide(current: Press) {
    const header = options.header()?.getBoundingClientRect();
    if (!header) return;
    slots = draggableCells().map((cell) => {
      const box = cell.getBoundingClientRect();
      return { fieldname: cell.dataset.dragColumn!, left: box.left - header.left, width: box.width };
    });
    if (!slots.some((slot) => slot.fieldname === current.fieldname)) slots = [];
    landing = slots.findIndex((slot) => slot.fieldname === current.fieldname);
    reducedMotion = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches ?? false;
    slidingFieldnames.value = slots.map((slot) => slot.fieldname);
  }

  /** Where the dragged column lands: past the middle of each other column the pointer has crossed,
   *  measured where the columns were when the drag began, so a slide never moves the target. */
  function place() {
    const current = drag.value;
    const header = options.header()?.getBoundingClientRect();
    const from = slots.findIndex((slot) => slot.fieldname === current?.fieldname);
    if (!current || !header || from < 0) return;
    // Columns the host changed mid-drag were never measured: drop the drag.
    if (shownOrder() !== slots.map((slot) => slot.fieldname).join()) return cancelDrag();
    const x = current.x - header.left;
    const others = slots.filter((_, index) => index !== from);
    const index = others.filter((slot) => slot.left + slot.width / 2 < x).length;
    before = index === from ? undefined : (others[index]?.fieldname ?? null);
    if (index === landing) return;
    landing = index;
    others.splice(index, 0, slots[from]);
    writeShifts(shiftsFor(others));
  }

  /** Each column's shift once the columns pack in `order`, keeping the gaps between slots. */
  function shiftsFor(order: Slot[]) {
    const shifts: Record<string, number> = {};
    let left = slots[0].left;
    order.forEach((slot, index) => {
      shifts[slot.fieldname] = left - slot.left;
      const next = slots[index + 1];
      const gap = next ? next.left - (slots[index].left + slots[index].width) : 0;
      left += slot.width + gap;
    });
    return shifts;
  }

  function writeShifts(shifts: Record<string, number>) {
    const viewport = options.viewport();
    for (const [fieldname, shift] of Object.entries(shifts)) {
      viewport?.style.setProperty(shiftVariable(fieldname), `${shift}px`);
    }
  }

  function slideBack() {
    writeShifts(Object.fromEntries(slots.map((slot) => [slot.fieldname, 0])));
    if (reducedMotion) return endSlide();
    slideBackTimer = window.setTimeout(endSlide, SLIDE_BACK_MS);
  }

  function endSlide() {
    clearTimeout(slideBackTimer);
    const viewport = options.viewport();
    for (const slot of slots) viewport?.style.removeProperty(shiftVariable(slot.fieldname));
    slots = [];
    landing = -1;
    if (slidingFieldnames.value.length) slidingFieldnames.value = [];
  }

  /** The style for a cell of `fieldname`, header or row; none when the column is not sliding. */
  function columnStyle(fieldname: string) {
    if (!slidingFieldnames.value.includes(fieldname)) return undefined;
    return {
      translate: `var(${shiftVariable(fieldname)}, 0px)`,
      transition: reducedMotion ? undefined : `translate ${SLIDE_MS}ms ease`,
    };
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
    place();
    frame = requestAnimationFrame(scrollStep);
  }

  function shownOrder() {
    return draggableCells()
      .map((cell) => cell.dataset.dragColumn)
      .join();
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
    window.removeEventListener("pointercancel", onPointerCancel);
    window.removeEventListener("keydown", onKeydown, true);
  }

  onScopeDispose(() => {
    stop();
    endSlide();
  });

  return { drag, startDrag, columnStyle };
}

// A character a custom property name cannot hold becomes its code, so two names never meet.
function shiftVariable(fieldname: string) {
  const name = fieldname.replace(/[^\w-]/g, (char) => `-${char.charCodeAt(0).toString(16)}-`);
  return `--list-column-shift-${name}`;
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
