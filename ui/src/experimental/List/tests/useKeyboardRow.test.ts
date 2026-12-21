import { afterEach, describe, expect, it, vi } from "vitest";
import { effectScope, nextTick, ref } from "vue";
import { useKeyboardRow } from "../useKeyboardRow";

const ROW_HEIGHT = 40;
const HEADER = 32;

/** A viewport 200px tall over `count` rows of 40px under a 32px sticky header; `mounted: null` passes no `isMounted`. */
function setup(
  count = 20,
  { scrollTop = 0, enabled = true, mounted = true as boolean | null } = {}
) {
  const keys = ref(Array.from({ length: count }, (_, index) => `R${index}`));
  const keyboardRow = ref<string | null>(null);
  const viewport = document.createElement("div");
  Object.defineProperty(viewport, "clientHeight", { value: 200 });
  let top = scrollTop;
  Object.defineProperty(viewport, "scrollTop", {
    get: () => top,
    set: (value: number) => (top = value),
  });
  const isEnabled = ref(enabled);
  const open = vi.fn();
  const scope = effectScope();
  const row = scope.run(() =>
    useKeyboardRow(keyboardRow, {
      keys: () => keys.value,
      enabled: () => isEnabled.value,
      viewport: () => viewport,
      rowBox: (index) => ({ top: HEADER + index * ROW_HEIGHT, height: ROW_HEIGHT }),
      stickyTop: () => HEADER,
      isMounted: mounted === null ? undefined : () => mounted,
      open,
    })
  )!;
  scopes.push(scope);
  return { keys, keyboardRow, viewport, isEnabled, open, row };
}

const scopes: ReturnType<typeof effectScope>[] = [];
afterEach(() => scopes.splice(0).forEach((scope) => scope.stop()));

describe("useKeyboardRow", () => {
  it("starts down at the first row in view and up at the last", () => {
    const down = setup(20, { scrollTop: 100 });
    down.row.move(1);
    // rows 0-2 sit under the header or above the viewport; R3 is the first whole row
    expect(down.keyboardRow.value).toBe("R3");

    const up = setup(20, { scrollTop: 100 });
    up.row.move(-1);
    // the view ends at 300px: R6 (272-312) is cut, so R5 is the last whole row
    expect(up.keyboardRow.value).toBe("R5");
  });

  it("starts at the last row when the rows end above the viewport's bottom", () => {
    const { keyboardRow, row } = setup(2);
    row.move(-1);
    expect(keyboardRow.value).toBe("R1");
  });

  it("steps one row and stops at both ends", () => {
    const { keyboardRow, row } = setup(3);
    row.move(1);
    expect(keyboardRow.value).toBe("R0");
    row.move(-1);
    expect(keyboardRow.value).toBe("R0");
    row.move(1);
    row.move(1);
    row.move(1);
    expect(keyboardRow.value).toBe("R2");
  });

  it("scrolls the least that shows the row clear of the sticky header", () => {
    const { keyboardRow, viewport, row } = setup(20);
    keyboardRow.value = "R3";
    row.move(1);
    // R4 ends at 232px, past the 200px view: scroll by 32px
    expect(viewport.scrollTop).toBe(32);
    row.move(1);
    expect(viewport.scrollTop).toBe(72);
    keyboardRow.value = "R1";
    row.move(-1);
    // R0 starts at 32px, which must sit right under the header
    expect(viewport.scrollTop).toBe(0);
  });

  it("does not scroll a row already in view", () => {
    const { keyboardRow, viewport, row } = setup(20);
    keyboardRow.value = "R0";
    row.move(1);
    expect(viewport.scrollTop).toBe(0);
  });

  it("goes when its key leaves the rows, and stays when a refresh keeps it", async () => {
    const { keys, keyboardRow } = setup(3);
    keyboardRow.value = "R1";
    keys.value = ["R0", "R1", "R2"];
    await nextTick();
    expect(keyboardRow.value).toBe("R1");
    keys.value = ["R0", "R2"];
    await nextTick();
    expect(keyboardRow.value).toBeNull();
  });

  it("opens the keyboard row, in a new tab when asked", () => {
    const { keyboardRow, open, row } = setup(3);
    row.open();
    expect(open).not.toHaveBeenCalled();
    keyboardRow.value = "R2";
    row.open();
    row.open({ newTab: true });
    expect(open.mock.calls).toEqual([
      ["R2", { newTab: false }],
      ["R2", { newTab: true }],
    ]);
  });

  it("scrolls a row that is not drawn into view and opens it at the next frame", async () => {
    const { keyboardRow, viewport, open, row } = setup(20, { mounted: false });
    keyboardRow.value = "R10";
    const opened = row.open();
    // R10 ends at 472px, past the 200px view
    expect(viewport.scrollTop).toBe(272);
    expect(open).not.toHaveBeenCalled();
    await opened;
    expect(open).toHaveBeenCalledWith("R10", { newTab: false });
  });

  it("opens a drawn row at once, with no scroll", () => {
    const { keyboardRow, viewport, open, row } = setup(20);
    keyboardRow.value = "R10";
    row.open();
    expect(viewport.scrollTop).toBe(0);
    expect(open).toHaveBeenCalledWith("R10", { newTab: false });
  });

  it("opens at once when the host draws every row", () => {
    const { keyboardRow, open, row } = setup(20, { mounted: null });
    keyboardRow.value = "R10";
    row.open();
    expect(open).toHaveBeenCalledWith("R10", { newTab: false });
  });

  it("opens a new tab with no scroll, drawn or not", () => {
    const { keyboardRow, viewport, open, row } = setup(20, { mounted: false });
    keyboardRow.value = "R10";
    row.open({ newTab: true });
    expect(viewport.scrollTop).toBe(0);
    expect(open).toHaveBeenCalledWith("R10", { newTab: true });
  });

  it("does nothing and draws nothing while off, as on a phone", () => {
    const { keyboardRow, open, row } = setup(3, { enabled: false });
    row.move(1);
    expect(keyboardRow.value).toBeNull();
    keyboardRow.value = "R1";
    expect(row.isKeyboardRow("R1")).toBe(false);
    row.open();
    expect(open).not.toHaveBeenCalled();
  });

  it("does nothing with no rows", () => {
    const { keys, keyboardRow, row } = setup(0);
    keys.value = [];
    row.move(1);
    expect(keyboardRow.value).toBeNull();
  });
});
