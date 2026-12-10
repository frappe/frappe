// A right-click on a computer opens the items at the cursor; the browser keeps its own menu where that fits better.
import { afterEach, describe, expect, it, vi } from "vitest";
import { createApp, h, nextTick, ref, type App } from "vue";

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

async function render(groups: ActionMenuGroup[]) {
  const host = document.createElement("div");
  document.body.appendChild(host);
  app = createApp({
    render: () =>
      h(ActionContextMenu, { groups }, () =>
        h("div", { "data-row": "" }, [
          h("p", { "data-text": "" }, "Thanks for the call"),
          h("a", { href: "https://example.com", "data-link": "" }, "link"),
        ])
      ),
  });
  app.mount(host);
  await nextTick();
  return host;
}

async function rightClick(element: Element) {
  element.dispatchEvent(new PointerEvent("pointerdown", { bubbles: true, button: 2 }));
  const event = new MouseEvent("contextmenu", {
    bubbles: true,
    cancelable: true,
    clientX: 10,
    clientY: 10,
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

  it("has no right-click menu on a phone", async () => {
    phone.value = true;
    const host = await render(groups);
    const event = await rightClick(host.querySelector("[data-text]")!);
    expect(event.defaultPrevented).toBe(false);
    expect(menuItem("Edit")).toBeUndefined();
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
    const [option] = group.options;
    const suffix = option.slots!.suffix!() as { props: { class: string } };
    expect(suffix.props.class).toContain("lucide-check");
    const event = new Event("select", { cancelable: true });
    option.onClick(event);
    expect(event.defaultPrevented).toBe(true);
    expect(onClick).toHaveBeenCalled();
  });
});
