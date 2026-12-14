// A right-click on a computer opens the items at the cursor; the browser keeps its own menu where that fits better.
import { afterEach, describe, expect, it, vi } from "vitest";
import { createApp, h, nextTick, ref, type App, type VNode } from "vue";

const phone = ref(false);
vi.mock("../../../composables/usePhone", () => ({ usePhone: () => phone }));

import ActionContextMenu from "../ActionContextMenu.vue";
import { menuOptions } from "../menuOptions";
import type { ActionMenuGroup } from "../types";

let app: App | undefined;

afterEach(() => {
  app?.unmount();
  app = undefined;
  phone.value = false;
  document.body.innerHTML = "";
  window.getSelection()?.removeAllRanges();
});

async function settle() {
  for (let i = 0; i < 5; i++) await nextTick();
  await new Promise((resolve) => setTimeout(resolve, 0));
}

function row() {
  return h("div", { "data-row": "" }, [
    h("p", { "data-text": "" }, "Thanks for the call"),
    h("a", { href: "https://example.com", "data-link": "" }, "link"),
    h("input", { "data-input": "" }),
  ]);
}

async function mount(render: () => VNode) {
  const host = document.createElement("div");
  document.body.appendChild(host);
  app = createApp({ render });
  app.mount(host);
  await nextTick();
  return host;
}

function render(groups: ActionMenuGroup[], props: { ownsLinks?: boolean } = {}) {
  return mount(() => h(ActionContextMenu, { groups, ...props }, row));
}

// an outer menu around its own space and an inner menu around a row
function renderNested(inner: ActionMenuGroup[], innerProps: { ownsLinks?: boolean } = {}) {
  const outer = [{ items: [{ label: "Outer", onClick }] }];
  return mount(() =>
    h(ActionContextMenu, { groups: outer, ownsLinks: true }, () =>
      h("section", [
        h("p", { "data-outer-space": "" }, "Details"),
        h(ActionContextMenu, { groups: inner, ...innerProps }, row),
      ])
    )
  );
}

async function rightClick(element: Element, { shiftKey = false } = {}) {
  element.dispatchEvent(new PointerEvent("pointerdown", { bubbles: true, button: 2 }));
  const event = new MouseEvent("contextmenu", {
    bubbles: true,
    cancelable: true,
    clientX: 10,
    clientY: 10,
    shiftKey,
  });
  element.dispatchEvent(event);
  await settle();
  return event;
}

function menuItem(label: string) {
  return [...document.querySelectorAll<HTMLElement>("[role='menuitem']")].find(
    (item) => item.textContent?.trim() === label
  );
}

const onClick = vi.fn();
const groups = [{ items: [{ label: "Edit", onClick }] }];

describe("ActionContextMenu", () => {
  it("opens the items at a right-click, and runs the one picked", async () => {
    const host = await render(groups);
    const event = await rightClick(host.querySelector("[data-text]")!);
    expect(event.defaultPrevented).toBe(true);
    menuItem("Edit")!.click();
    await settle();
    expect(onClick).toHaveBeenCalledOnce();
  });

  it("lets the row it wraps grow, so a card keeps the full width", async () => {
    const host = await render(groups);
    const trigger = host.querySelector("[data-row]")!.parentElement!.parentElement!;
    expect(trigger.classList).toContain("grow");
  });

  it("keeps the browser's menu on a link", async () => {
    const host = await render(groups);
    const event = await rightClick(host.querySelector("[data-link]")!);
    expect(event.defaultPrevented).toBe(false);
    expect(menuItem("Edit")).toBeUndefined();
  });

  it("keeps the browser's menu inside selected text", async () => {
    const host = await render(groups);
    const text = host.querySelector("[data-text]")!;
    window.getSelection()!.selectAllChildren(text);
    const event = await rightClick(text);
    expect(event.defaultPrevented).toBe(false);
  });

  it("keeps the browser's menu when there is nothing to show", async () => {
    const host = await render([{ items: [] }]);
    const event = await rightClick(host.querySelector("[data-text]")!);
    expect(event.defaultPrevented).toBe(false);
  });

  it("keeps the browser's menu with Shift held", async () => {
    const host = await render(groups);
    const event = await rightClick(host.querySelector("[data-text]")!, { shiftKey: true });
    expect(event.defaultPrevented).toBe(false);
    expect(menuItem("Edit")).toBeUndefined();
  });

  it("opens on a link it owns, and keeps the browser's menu on its inputs", async () => {
    const host = await render(groups, { ownsLinks: true });
    const onInput = await rightClick(host.querySelector("[data-input]")!);
    expect(onInput.defaultPrevented).toBe(false);
    const onLink = await rightClick(host.querySelector("[data-link]")!);
    expect(onLink.defaultPrevented).toBe(true);
    expect(menuItem("Edit")).toBeDefined();
  });

  it("shows an item's key at the end of its row, and a check over it", async () => {
    const host = await render([
      {
        items: [
          { label: "Edit", shortcut: "E", onClick },
          { label: "Ascending", shortcut: "A", checked: true, onClick },
        ],
      },
    ]);
    await rightClick(host.querySelector("[data-text]")!);
    const key = menuItem("EditE")!.querySelector("[data-slot='keyboard-shortcut']")!;
    expect(key.getAttribute("aria-label")).toBe("Shortcut E");
    const checked = menuItem("Ascending")!;
    expect(checked.querySelector("[data-slot='keyboard-shortcut']")).toBeNull();
    expect(checked.querySelector(".lucide-check")).not.toBeNull();
  });

  it("has no right-click menu on a phone", async () => {
    phone.value = true;
    const host = await render(groups);
    const event = await rightClick(host.querySelector("[data-text]")!);
    expect(event.defaultPrevented).toBe(false);
    expect(menuItem("Edit")).toBeUndefined();
  });
});

describe("ActionContextMenu inside another", () => {
  const inner = [{ items: [{ label: "Inner", onClick }] }];

  it("opens only the inner menu on the inner row", async () => {
    const host = await renderNested(inner);
    const event = await rightClick(host.querySelector("[data-text]")!);
    expect(event.defaultPrevented).toBe(true);
    expect(menuItem("Inner")).toBeDefined();
    expect(menuItem("Outer")).toBeUndefined();
  });

  it("opens the outer menu on space outside the inner row", async () => {
    const host = await renderNested(inner);
    await rightClick(host.querySelector("[data-outer-space]")!);
    expect(menuItem("Outer")).toBeDefined();
    expect(menuItem("Inner")).toBeUndefined();
  });

  it("keeps the outer menu shut when the inner one gives the browser's menu", async () => {
    const host = await renderNested(inner);
    // the outer menu owns links, the inner one does not: the inner one decides
    const onLink = await rightClick(host.querySelector("[data-link]")!);
    const withShift = await rightClick(host.querySelector("[data-text]")!, { shiftKey: true });
    expect([onLink.defaultPrevented, withShift.defaultPrevented]).toEqual([false, false]);
    expect(menuItem("Outer")).toBeUndefined();
  });

  it("ends the right-click at the inner menu, so an ancestor's own listener misses it", async () => {
    const heard = vi.fn();
    const host = await mount(() =>
      h("div", { onContextmenu: heard }, [h(ActionContextMenu, { groups: inner }, row)])
    );
    await rightClick(host.querySelector("[data-text]")!);
    await rightClick(host.querySelector("[data-link]")!);
    expect(heard).not.toHaveBeenCalled();
  });

  it("keeps the outer menu shut when the inner one has nothing to show", async () => {
    const host = await renderNested([{ items: [] }]);
    const event = await rightClick(host.querySelector("[data-text]")!);
    expect(event.defaultPrevented).toBe(false);
    expect(menuItem("Outer")).toBeUndefined();
  });
});

describe("menuOptions", () => {
  it("drops empty groups and keeps a red item red", () => {
    const options = menuOptions([
      { label: "Empty", items: [] },
      { items: [{ label: "Delete", theme: "red", onClick }] },
    ]);
    expect(options).toHaveLength(1);
    expect(options[0]).toMatchObject({ hideLabel: true });
    expect(options[0].options[0]).toMatchObject({ label: "Delete", theme: "red" });
  });

  it("marks a checked item, and keeps the menu open for a keepOpen item", () => {
    const [group] = menuOptions([
      { items: [{ label: "Ascending", checked: true, keepOpen: true, onClick }] },
    ]);
    const [option] = group.options as any[];
    const suffix = option.slots!.suffix!() as { props: { class: string } };
    expect(suffix.props.class).toContain("lucide-check");
    const event = new Event("select", { cancelable: true });
    option.onClick(event);
    expect(event.defaultPrevented).toBe(true);
    expect(onClick).toHaveBeenCalled();
  });

  it("turns an item's items into a submenu", () => {
    const pick = vi.fn();
    const [group] = menuOptions([
      { items: [{ label: "Status", items: [{ label: "Won", shortcut: "W", onClick: pick }] }] },
    ]);
    const [status] = group.options as any[];
    expect(status.onClick).toBeUndefined();
    expect(status.submenu).toHaveLength(1);
    expect(status.submenu[0]).toMatchObject({ label: "Won" });
    status.submenu[0].onClick(new Event("select"));
    expect(pick).toHaveBeenCalledOnce();
  });
});
