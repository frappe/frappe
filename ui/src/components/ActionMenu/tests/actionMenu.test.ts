// On a phone the menu opens as a BottomSheet, never a Dropdown.
import { afterEach, describe, expect, it, vi } from "vitest";
import { createApp, h, nextTick, ref, type App } from "vue";

const phone = ref(true);
vi.mock("../../../composables/usePhone", () => ({ usePhone: () => phone }));

import ActionMenu from "../ActionMenu.vue";

let app: App | undefined;

afterEach(() => {
  app?.unmount();
  app = undefined;
  document.body.innerHTML = "";
});

async function render(onClick: () => void, register?: (app: App) => void) {
  const host = document.createElement("div");
  document.body.appendChild(host);
  const groups = [
    {
      label: "Today",
      items: [{ label: "Morning", suffix: "9:00 AM", onClick }],
    },
  ];
  app = createApp({
    render: () =>
      h(ActionMenu, { groups, title: "Schedule send" }, () =>
        h("button", { "data-trigger": "" })
      ),
  });
  register?.(app);
  app.mount(host);
  await nextTick();
  return host;
}

async function settle() {
  for (let i = 0; i < 5; i++) await nextTick();
  await new Promise((resolve) => setTimeout(resolve, 0));
}

describe("ActionMenu on a phone", () => {
  it("lists the items in a bottom sheet, which a pick closes", async () => {
    const onClick = vi.fn();
    const host = await render(onClick);
    host.querySelector<HTMLElement>("[data-trigger]")!.click();
    await settle();

    const sheet = document.body.querySelector("[data-action-menu-sheet]")!;
    expect(sheet.textContent).toContain("Today");
    expect(sheet.textContent).toContain("9:00 AM");
    sheet.querySelector("button")!.click();
    await settle();

    expect(onClick).toHaveBeenCalledOnce();
    expect(document.body.querySelector("[data-action-menu-sheet]")).toBeNull();
  });

  it("keeps its rows native buttons when the app registers a global Button", async () => {
    const onClick = vi.fn();
    const host = await render(onClick, (app) =>
      app.component("Button", {
        render: () => h("span", { "data-app-button": "" }),
      })
    );
    host.querySelector<HTMLElement>("[data-trigger]")!.click();
    await settle();

    const sheet = document.body.querySelector("[data-action-menu-sheet]")!;
    expect(sheet.querySelector("[data-app-button]")).toBeNull();
    const row = sheet.querySelector("[data-slot=item-list-row]")!;
    expect(row.closest("button")?.textContent).toContain("Morning");
    row.closest("button")!.click();
    await settle();
    expect(onClick).toHaveBeenCalledOnce();
  });
});
