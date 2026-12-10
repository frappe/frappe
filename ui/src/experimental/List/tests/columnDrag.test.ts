// A header drag reorders columns: a press past 4px drags, the drop emits column-move, a click still sorts.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { nextTick, reactive, ref } from "vue";

const phone = ref(false);
vi.mock("../../../composables/usePhone", () => ({ usePhone: () => phone }));

import { List } from "../index";
import { flush, mount, unmountAll } from "./mount";

const columns = [
  { fieldname: "name", label: "Name" },
  { fieldname: "status", label: "Status" },
  { fieldname: "amount", label: "Amount", align: "right" as const, width: "120px" },
];
const rows = [{ name: "A", status: "Open", amount: 10 }];

// Header cells 100px wide with 8px gaps: name 0–100, status 108–208, amount 216–316.
const CELL_LEFT: Record<string, number> = { name: 0, status: 108, amount: 216, _actions: 324 };

beforeEach(() => {
  vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockImplementation(function (
    this: HTMLElement
  ) {
    const left = CELL_LEFT[this.dataset.dragColumn ?? ""];
    const box = left === undefined ? { left: 0, right: 1000, top: 0, bottom: 600 } : { left, right: left + 100, top: 0, bottom: 32 };
    return { ...box, x: box.left, y: box.top, width: box.right - box.left, height: box.bottom - box.top, toJSON() {} } as DOMRect;
  });
});

afterEach(() => {
  vi.restoreAllMocks();
  unmountAll();
  phone.value = false;
});

async function mountList(props: Record<string, unknown> = {}) {
  const state = reactive({ sort: [] as { fieldname: string; direction: string }[] });
  const onColumnMove = vi.fn();
  const { root } = await mount(List, {
    columns,
    rows,
    get sort() {
      return state.sort;
    },
    "onUpdate:sort": (value: typeof state.sort) => (state.sort = value),
    onColumnMove,
    ...props,
  });
  return { root, state, onColumnMove };
}

function sortButton(root: HTMLElement, label: string) {
  return [...root.querySelectorAll<HTMLButtonElement>("[data-slot='list-header-cell'] button")].find(
    (button) => button.textContent?.trim() === label
  )!;
}

function pointer(type: string, x: number, target: EventTarget = window) {
  target.dispatchEvent(
    new PointerEvent(type, { bubbles: true, button: 0, isPrimary: true, clientX: x, clientY: 16 })
  );
}

/** Press on a header, move through the points, release there, then the click the release makes. */
async function dragHeader(root: HTMLElement, label: string, ...points: number[]) {
  const button = sortButton(root, label);
  pointer("pointerdown", points[0], button);
  for (const x of points.slice(1)) pointer("pointermove", x);
  await nextTick();
  pointer("pointerup", points.at(-1)!);
  button.click();
  await flush();
}

describe("List column drag", () => {
  it("a press that moves less than 4px is a click: it sorts and moves nothing", async () => {
    const { root, state, onColumnMove } = await mountList();
    await dragHeader(root, "Name", 50, 52);
    expect(state.sort).toEqual([{ fieldname: "name", direction: "asc" }]);
    expect(onColumnMove).not.toHaveBeenCalled();
  });

  it("drops a column at the end, and the click that ends the drag does not sort", async () => {
    const { root, state, onColumnMove } = await mountList();
    await dragHeader(root, "Name", 50, 60, 300);
    expect(onColumnMove).toHaveBeenCalledWith({ fieldname: "name", before: null });
    expect(state.sort).toEqual([]);
  });

  it("drops a column to the left, before the first", async () => {
    const { root, onColumnMove } = await mountList();
    await dragHeader(root, "Amount", 266, 250, 20);
    expect(onColumnMove).toHaveBeenCalledWith({ fieldname: "amount", before: "name" });
  });

  it("drops between two columns", async () => {
    const { root, onColumnMove } = await mountList();
    await dragHeader(root, "Name", 50, 60, 230);
    expect(onColumnMove).toHaveBeenCalledWith({ fieldname: "name", before: "amount" });
  });

  it("drops nothing back on its own place", async () => {
    const { root, onColumnMove } = await mountList();
    await dragHeader(root, "Status", 150, 160, 120);
    expect(onColumnMove).not.toHaveBeenCalled();
  });

  it("shows the label by the pointer, a drop line in the gap, and dims the source", async () => {
    const { root } = await mountList();
    const button = sortButton(root, "Name");
    pointer("pointerdown", 50, button);
    pointer("pointermove", 60);
    pointer("pointermove", 230);
    await nextTick();
    expect(document.querySelector("[data-drag-label]")?.textContent?.trim()).toBe("Name");
    const line = document.querySelector<HTMLElement>("[data-drop-line]")!;
    expect(line.style.left).toBe("211px");
    expect(button.closest("[data-drag-column]")!.className).toContain("opacity-40");
    pointer("pointerup", 230);
    await nextTick();
    expect(document.querySelector("[data-drag-label]")).toBeNull();
  });

  it("Escape cancels the drag: nothing moves and the release does not sort", async () => {
    const { root, state, onColumnMove } = await mountList();
    const button = sortButton(root, "Name");
    pointer("pointerdown", 50, button);
    pointer("pointermove", 60);
    pointer("pointermove", 300);
    window.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
    await nextTick();
    expect(document.querySelector("[data-drag-label]")).toBeNull();
    pointer("pointerup", 300);
    button.click();
    await flush();
    expect(onColumnMove).not.toHaveBeenCalled();
    expect(state.sort).toEqual([]);
  });

  it("does not drag when the host does not listen to column-move", async () => {
    const { root } = await mountList({ onColumnMove: undefined });
    expect(root.querySelector("[data-drag-column]")).toBeNull();
    pointer("pointerdown", 50, sortButton(root, "Name"));
    pointer("pointermove", 300);
    await nextTick();
    expect(document.querySelector("[data-drag-label]")).toBeNull();
  });

  it("does not drag on a phone", async () => {
    phone.value = true;
    const { root, onColumnMove } = await mountList();
    expect(root.querySelector("[data-drag-column]")).toBeNull();
    await dragHeader(root, "Name", 50, 60, 300);
    expect(onColumnMove).not.toHaveBeenCalled();
  });

  it("drags no column with menu false, and drops before it never", async () => {
    const actions = { fieldname: "_actions", label: "", sortable: false, menu: false };
    const { root, onColumnMove } = await mountList({ columns: [...columns, actions] });
    expect(root.querySelectorAll("[data-drag-column]")).toHaveLength(3);
    await dragHeader(root, "Name", 50, 60, 380);
    expect(onColumnMove).toHaveBeenCalledWith({ fieldname: "name", before: null });
  });
});
