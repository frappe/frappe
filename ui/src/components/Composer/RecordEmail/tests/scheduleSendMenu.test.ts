// The chevron joined to Send: a disabled one opens nothing, and the slots are read as the menu opens.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createApp, h, nextTick, ref, type App } from "vue";
import { setConfig } from "frappe-ui";

const phone = ref(false);
vi.mock("../../../../composables/usePhone", () => ({ usePhone: () => phone }));

import ScheduleSendMenu from "../ScheduleSendMenu.vue";

let app: App | undefined;

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"] });
  setConfig("systemTimezone", "UTC");
});
afterEach(() => {
  app?.unmount();
  app = undefined;
  phone.value = false;
  vi.useRealTimers();
  setConfig("systemTimezone", null);
  document.body.innerHTML = "";
});

async function render(disabled = false) {
  const host = document.createElement("div");
  document.body.appendChild(host);
  app = createApp({ render: () => h(ScheduleSendMenu, { disabled }) });
  app.mount(host);
  await settle();
  return host.querySelector<HTMLButtonElement>("[data-schedule-send]")!;
}

async function settle() {
  for (let i = 0; i < 5; i++) await nextTick();
  await new Promise((resolve) => setTimeout(resolve, 0));
}

function openByPointer(trigger: HTMLElement) {
  trigger.dispatchEvent(
    new PointerEvent("pointerdown", {
      bubbles: true,
      button: 0,
      pointerType: "mouse",
    })
  );
  trigger.click();
}

const menuText = () =>
  [
    ...document.body.querySelectorAll(
      '[role="menu"], [data-action-menu-sheet]'
    ),
  ]
    .map((menu) => menu.textContent)
    .join("");

for (const device of ["a computer", "a phone"])
  describe(`on ${device}`, () => {
    beforeEach(() => (phone.value = device === "a phone"));

    it("does not open while disabled", async () => {
      const trigger = await render(true);
      openByPointer(trigger);
      trigger.parentElement!.click();
      await settle();
      expect(menuText()).toBe("");
    });

    it("offers only the slots still ahead when the menu opens, not when it was drawn", async () => {
      vi.setSystemTime(new Date("2026-12-02T08:00:00Z"));
      const trigger = await render();
      vi.setSystemTime(new Date("2026-12-02T10:00:00Z"));
      openByPointer(trigger);
      await settle();
      expect(menuText()).toContain("Today");
      expect(menuText()).not.toMatch(/Today.*Morning.*Tomorrow/);
      expect(menuText()).toMatch(/Today.*Afternoon.*Tomorrow.*Morning/);
    });
  });

it("reads the slots again when the keyboard opens the menu", async () => {
  vi.setSystemTime(new Date("2026-12-02T08:00:00Z"));
  const trigger = await render();
  vi.setSystemTime(new Date("2026-12-02T15:00:00Z"));
  trigger.focus();
  trigger.dispatchEvent(
    new KeyboardEvent("keydown", { key: "Enter", bubbles: true })
  );
  await settle();
  expect(menuText()).toMatch(/Today.*Evening.*Tomorrow/);
  expect(menuText()).not.toMatch(/Today.*Afternoon.*Tomorrow/);
});
