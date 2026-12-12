// A host's `TableSettingsKey` component sits in the grid's header corner and gets the table field.
import { afterEach, describe, expect, it, vi } from "vitest";
import { createApp, defineComponent, h } from "vue";
import type { App, Component } from "vue";

vi.mock("frappe-ui", async (importOriginal) => ({
  ...((await importOriginal()) as Record<string, unknown>),
  ...(await import("../../Grid/tests/menuStubs")),
}));

import TableField from "../TableField.vue";
import { TableSettingsKey } from "../types";
import { ResolveFieldKey } from "../../FormLayout/types";

const StubField = defineComponent({
  props: { field: { type: Object, required: true }, modelValue: null },
  setup: (props) => () => h("input", { value: props.modelValue ?? "" }),
});

const Gear = defineComponent({
  props: { field: { type: Object, required: true } },
  setup: (props) => () => h("button", { "data-gear": props.field.options }, "Columns"),
});

let app: App | undefined;
let host: HTMLElement | undefined;

afterEach(() => {
  app?.unmount();
  host?.remove();
});

function render(settings?: Component, readOnly = false, hidden = false) {
  host = document.createElement("div");
  document.body.appendChild(host);
  app = createApp({
    render: () =>
      h(TableField, {
        field: {
          fieldname: "items",
          fieldtype: "Table",
          options: "Sales Item",
          readOnly,
          childFields: [
            { fieldname: "qty", fieldtype: "Data", label: "Qty", override: { hidden } },
          ],
        },
        modelValue: [{ name: "a", qty: 1 }],
      }),
  });
  app.provide(ResolveFieldKey, () => StubField);
  if (settings) app.provide(TableSettingsKey, settings);
  app.mount(host);
}

describe("a Table field's header settings", () => {
  it("draws the host's component in the header corner, with the table field", () => {
    render(Gear);
    const gear = host!.querySelector<HTMLElement>("[data-gear]")!;
    expect(gear.dataset.gear).toBe("Sales Item");
    expect(gear.closest(".sticky.right-0")).not.toBeNull();
  });

  it("draws it on a read-only table too", () => {
    render(Gear, true);
    expect(host!.querySelector("[data-gear]")).not.toBeNull();
  });

  it("keeps it reachable when the host hid every column", () => {
    render(Gear, false, true);
    expect(host!.textContent).toContain("No columns to display");
    expect(host!.querySelector("[data-gear]")).not.toBeNull();
  });

  it("leaves the corner empty with no host component", () => {
    render();
    expect(host!.querySelector("[data-gear]")).toBeNull();
  });
});
