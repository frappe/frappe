import { afterEach, describe, expect, it, vi } from "vitest";
import { h, reactive, ref } from "vue";

const phone = ref(false);
vi.mock("../../../composables/usePhone", () => ({ usePhone: () => phone }));

import { List } from "../index";
import type { ListRowData } from "../types";
import { flush, mount, unmountAll } from "./mount";

const columns = [{ fieldname: "name", label: "Name" }];
const rows = [{ name: "A" }, { name: "B" }, { name: "C" }];
const rowLink = (row: ListRowData) => `/lead/${row.name}`;
const manyRows = Array.from({ length: 20 }, (_, index) => ({ name: `R${index}` }));

type ListHandle = {
  viewportElement: HTMLElement;
  moveKeyboardRow: (delta: 1 | -1) => void;
  openKeyboardRow: (options?: { newTab?: boolean }) => Promise<void>;
};

afterEach(() => {
  unmountAll();
  phone.value = false;
  vi.restoreAllMocks();
});

async function settle() {
  await new Promise((resolve) => setTimeout(resolve));
  await flush();
}

/** The List with its keyboard row bound to `state`, and its exposed handle. */
async function mountList(props: Record<string, unknown> = {}) {
  const state = reactive({ keyboardRow: null as string | null, rows: props.rows ?? rows });
  const handle = ref<ListHandle>();
  const host = {
    render: () =>
      h(List, {
        ref: handle,
        columns,
        rowLink,
        ...props,
        rows: state.rows,
        keyboardRow: state.keyboardRow,
        "onUpdate:keyboardRow": (value: string | null) => (state.keyboardRow = value),
      }),
  };
  const mounted = await mount(host);
  return { ...mounted, state, list: () => handle.value! };
}

/** As a browser does, a scrollTop change fires the scroll event at the next frame. */
function scrollOnNextFrame(viewport: HTMLElement) {
  let top = 0;
  Object.defineProperty(viewport, "scrollTop", {
    get: () => top,
    set: (value: number) => {
      top = value;
      requestAnimationFrame(() => viewport.dispatchEvent(new Event("scroll")));
    },
  });
  return viewport;
}

function markedRows(root: HTMLElement) {
  return [...root.querySelectorAll<HTMLElement>("[data-slot='list-row'][data-keyboard-row]")];
}

describe("List keyboard row", () => {
  it("moves through the rows and marks the keyboard row", async () => {
    const { root, state, list } = await mountList();
    expect(markedRows(root)).toHaveLength(0);

    list().moveKeyboardRow(1);
    await flush();
    list().moveKeyboardRow(1);
    await flush();

    expect(state.keyboardRow).toBe("B");
    expect(markedRows(root).map((row) => row.getAttribute("href"))).toEqual(["/lead/B"]);
  });

  it("draws a keyboard row the host sets", async () => {
    const { root, state } = await mountList();
    state.keyboardRow = "C";
    await flush();
    expect(markedRows(root)[0].getAttribute("href")).toBe("/lead/C");
  });

  it("opens the keyboard row as a click on it does", async () => {
    const { root, router, state, list } = await mountList();
    const clicks = vi.fn();
    root.addEventListener("click", clicks);
    state.keyboardRow = "B";
    await flush();

    list().openKeyboardRow();
    expect(clicks).toHaveBeenCalledOnce();
    await settle();

    expect(router.currentRoute.value.path).toBe("/lead/B");
  });

  it("scrolls a keyboard row that is not drawn into view, then clicks it", async () => {
    const { root, router, state, list } = await mountList({ rows: manyRows });
    const viewport = scrollOnNextFrame(list().viewportElement);
    const clicks = vi.fn();
    root.addEventListener("click", clicks);
    state.keyboardRow = "R15";
    await flush();
    expect(markedRows(root)).toHaveLength(0);

    await list().openKeyboardRow();
    await settle();

    expect(viewport.scrollTop).toBeGreaterThan(0);
    expect(clicks).toHaveBeenCalledOnce();
    expect(router.currentRoute.value.path).toBe("/lead/R15");
  });

  it("does not scroll a keyboard row that is drawn", async () => {
    const { state, list } = await mountList({ rows: manyRows });
    const viewport = scrollOnNextFrame(list().viewportElement);
    state.keyboardRow = "R2";
    await flush();

    await list().openKeyboardRow();

    expect(viewport.scrollTop).toBe(0);
  });

  it("follows the link when the keyboard row is still not drawn", async () => {
    const { root, router, state, list } = await mountList({ rows: manyRows });
    const clicks = vi.fn();
    root.addEventListener("click", clicks);
    state.keyboardRow = "R15";
    await flush();

    await list().openKeyboardRow();
    await settle();

    expect(clicks).not.toHaveBeenCalled();
    expect(router.currentRoute.value.path).toBe("/lead/R15");
  });

  it("opens the row Enter was pressed on when the keyboard row moves during the wait", async () => {
    const { root, router, state, list } = await mountList({ rows: manyRows });
    scrollOnNextFrame(list().viewportElement);
    state.keyboardRow = "R8";
    await flush();
    expect(markedRows(root)).toHaveLength(0);

    const opened = list().openKeyboardRow();
    state.keyboardRow = "R4";
    await flush();
    await opened;
    await settle();

    expect(router.currentRoute.value.path).toBe("/lead/R8");
  });

  it("opens the keyboard row's link in a new tab", async () => {
    const open = vi.spyOn(window, "open").mockReturnValue(null);
    const { router, state, list } = await mountList();
    state.keyboardRow = "C";
    await flush();

    list().openKeyboardRow({ newTab: true });
    await settle();

    expect(open).toHaveBeenCalledWith("/lead/C", "_blank", "noopener");
    expect(router.currentRoute.value.path).toBe("/");
  });

  it("opens nothing without rowLink", async () => {
    const { router, state, list } = await mountList({ rowLink: undefined });
    state.keyboardRow = "A";
    await flush();
    list().openKeyboardRow();
    await settle();
    expect(router.currentRoute.value.path).toBe("/");
  });

  it("clears the keyboard row when its row leaves the list", async () => {
    const { state } = await mountList();
    state.keyboardRow = "B";
    await flush();
    state.rows = [{ name: "A" }, { name: "B" }];
    await flush();
    expect(state.keyboardRow).toBe("B");
    state.rows = [{ name: "A" }];
    await flush();
    expect(state.keyboardRow).toBeNull();
  });

  it("has no keyboard row on a phone", async () => {
    phone.value = true;
    const { root, state, list } = await mountList();
    list().moveKeyboardRow(1);
    expect(state.keyboardRow).toBeNull();
    state.keyboardRow = "A";
    await flush();
    expect(markedRows(root)).toHaveLength(0);
  });
});
