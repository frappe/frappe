// The buttons a host places on a field's value: none without a provider, one as an icon, more as a menu.
import { afterEach, describe, expect, it, vi } from "vitest";
import { createApp, h, nextTick, ref, type App } from "vue";

const phone = ref(false);
vi.mock("../../../composables/usePhone", () => ({ usePhone: () => phone }));

import FieldActionButtons from "../FieldActionButtons.vue";
import {
  FieldActionsKey,
  isEmailField,
  isPhoneField,
  type FieldAction,
  type FieldActions,
} from "../types";

const FIELD = {
  fieldname: "email_id",
  fieldtype: "Data",
  options: "Email",
  label: "Email",
};
const RECORD = { doctype: "Lead", name: "L-1", surface: "list" as const };

let app: App | undefined;

afterEach(() => {
  phone.value = false;
  app?.unmount();
  app = undefined;
  document.body.innerHTML = "";
});

async function render(
  actions?: FieldActions,
  value: unknown = "a@example.com",
  onRowClick = vi.fn()
) {
  const host = document.createElement("div");
  document.body.appendChild(host);
  app = createApp({
    render: () =>
      h("div", { onClick: onRowClick }, [
        h(FieldActionButtons, { field: FIELD, value, record: RECORD }),
      ]),
  });
  if (actions) app.provide(FieldActionsKey, actions);
  app.mount(host);
  await nextTick();
  return host;
}

async function settle() {
  for (let i = 0; i < 5; i++) await nextTick();
  await new Promise((resolve) => setTimeout(resolve, 0));
}

const action = (label: string, run = vi.fn()): FieldAction => ({
  label,
  icon: "lucide-mail",
  run,
});

describe("FieldActionButtons", () => {
  it("draws nothing with no provider", async () => {
    const host = await render();
    expect(host.querySelector("button")).toBeNull();
  });

  it("draws one action as an icon button that runs it", async () => {
    const run = vi.fn();
    const actions = { for: vi.fn(() => [action("Email", run)]) };
    const host = await render(actions);

    const button = host.querySelector<HTMLButtonElement>(
      '[data-slot="field-action"]'
    )!;
    expect(button.getAttribute("aria-label")).toBe("Email");
    expect(button.querySelector(".lucide-mail")).not.toBeNull();
    expect(actions.for).toHaveBeenCalledWith(FIELD, "a@example.com", RECORD);

    button.click();
    expect(run).toHaveBeenCalledOnce();
  });

  it("draws two or more behind a menu button", async () => {
    const host = await render({ for: () => [action("Email"), action("Copy")] });
    expect(host.querySelector('[data-slot="field-action"]')).toBeNull();
    expect(host.querySelector('[data-slot="field-actions"]')).not.toBeNull();
  });

  describe("the menu", () => {
    async function openMenu(onRowClick = vi.fn()) {
      const email = vi.fn();
      const call = vi.fn();
      const host = await render(
        {
          for: () => [
            action("Email", email),
            { ...action("Call", call), unavailable: "Calling is not set up" },
          ],
        },
        "a@example.com",
        onRowClick
      );
      const trigger = host.querySelector<HTMLElement>(
        '[data-slot="field-actions"]'
      )!;
      trigger.dispatchEvent(
        new PointerEvent("pointerdown", {
          bubbles: true,
          button: 0,
          pointerType: "mouse",
        })
      );
      trigger.click();
      await settle();
      return { email, call };
    }

    const item = (label: string) =>
      [
        ...document.body.querySelectorAll<HTMLElement>(
          '[role="menuitem"], [data-action-menu-sheet] button'
        ),
      ].find((one) => one.textContent?.includes(label))!;

    for (const device of ["a computer", "a phone"])
      it(`opens on ${device}, runs an item, and skips a disabled one`, async () => {
        phone.value = device === "a phone";
        const onRowClick = vi.fn();
        const { email, call } = await openMenu(onRowClick);

        expect(item("Email")).toBeTruthy();
        expect(onRowClick).not.toHaveBeenCalled();
        item("Call").click();
        await settle();
        expect(call).not.toHaveBeenCalled();
        item("Email").click();
        await settle();
        expect(email).toHaveBeenCalledOnce();
      });
  });

  it("draws nothing for an empty value, without asking the host", async () => {
    const actions = { for: vi.fn(() => [action("Email")]) };
    const host = await render(actions, "  ");
    expect(host.querySelector("button")).toBeNull();
    expect(actions.for).not.toHaveBeenCalled();
  });

  it("keeps the row's click to itself", async () => {
    const onRowClick = vi.fn();
    const host = await render(
      { for: () => [action("Email")] },
      "a@example.com",
      onRowClick
    );
    host
      .querySelector<HTMLButtonElement>('[data-slot="field-action"]')!
      .click();
    expect(onRowClick).not.toHaveBeenCalled();
  });

  describe("an action that cannot run", () => {
    const blocked = (run = vi.fn()) => ({
      for: () => [
        {
          ...action("Email", run),
          unavailable: "Email is not set up for Lead",
        },
      ],
    });

    it("still shows, disabled", async () => {
      const host = await render(blocked());
      const button = host.querySelector<HTMLButtonElement>(
        '[data-slot="field-action"]'
      )!;
      expect(button).not.toBeNull();
      expect(button.disabled).toBe(true);
    });

    it("says why in its tooltip", async () => {
      const host = await render(blocked());
      const trigger = host.querySelector<HTMLElement>(
        '[data-slot="field-action"]'
      )!.parentElement!;
      trigger.dispatchEvent(new PointerEvent("pointermove", { bubbles: true }));
      trigger.dispatchEvent(new FocusEvent("focus", { bubbles: true }));
      trigger.dispatchEvent(new MouseEvent("mouseenter", { bubbles: true }));
      await new Promise((resolve) => setTimeout(resolve, 800));
      await nextTick();
      expect(document.body.textContent).toContain(
        "Email is not set up for Lead"
      );
    });

    it("does not run, and does not reach the row, on a click", async () => {
      const run = vi.fn();
      const onRowClick = vi.fn();
      const host = await render(blocked(run), "a@example.com", onRowClick);
      const button = host.querySelector<HTMLButtonElement>(
        '[data-slot="field-action"]'
      )!;
      button.click();
      button.parentElement!.click();
      expect(run).not.toHaveBeenCalled();
      expect(onRowClick).not.toHaveBeenCalled();
    });
  });

  it("draws nothing when the host has no action for the value", async () => {
    const host = await render({ for: () => [] });
    expect(host.querySelector("button")).toBeNull();
  });
});

describe("isEmailField", () => {
  it("is a Data field with options Email", () => {
    expect(isEmailField(FIELD)).toBe(true);
    expect(isEmailField({ ...FIELD, options: "Phone" })).toBe(false);
    expect(
      isEmailField({
        fieldname: "x",
        fieldtype: "Small Text",
        options: "Email",
      })
    ).toBe(false);
  });
});

describe("isPhoneField", () => {
  it("is a Phone field, or a Data field with options Phone", () => {
    expect(isPhoneField({ fieldname: "x", fieldtype: "Phone" })).toBe(true);
    expect(isPhoneField({ ...FIELD, options: "Phone" })).toBe(true);
    expect(isPhoneField(FIELD)).toBe(false);
  });
});
