// Column patches reach a table's grid columns, every grid row and the row dialog.
import { afterEach, describe, expect, it, vi } from "vitest";
import { createApp, defineComponent, h, nextTick, ref } from "vue";
import type { App } from "vue";

vi.mock("frappe-ui", async (importOriginal) => {
  const real = (await importOriginal()) as Record<string, unknown>;
  return {
    ...real,
    ...(await import("../../Grid/tests/menuStubs")),
    Dialog: defineComponent({
      props: { open: { type: Boolean, default: false } },
      emits: ["update:open"],
      setup: (props, { slots }) => () =>
        props.open ? h("div", { "data-dialog": "" }, slots.default?.()) : null,
    }),
  };
});

vi.mock("../FormLayoutTabs.vue", () => ({
  default: defineComponent({
    props: { tabs: { type: Array, default: () => [] } },
    setup: (props, { slots }) => () =>
      h(
        "div",
        (props.tabs as any[]).map((tab) => slots["tab-panel"]?.({ tab }))
      ),
  }),
}));

vi.mock("../useFieldTypes", () => ({
  useFieldTypes: () => ({ resolve: () => StubField }),
}));

import TableField from "../../Fields/TableField.vue";
import { applyColumnPatches, applyFieldPatch, columnPatches } from "../fieldPatch";
import { ResolveFieldKey } from "../types";
import type { FieldNode, FormLayoutSchema } from "../types";

const StubField = defineComponent({
  props: { field: { type: Object, required: true }, modelValue: null },
  setup: (props) => () =>
    h("input", {
      "data-fieldname": props.field.fieldname,
      "data-reqd": String(!!props.field.reqd),
      placeholder: props.field.placeholder,
      value: props.modelValue ?? "",
    }),
});

const qty: FieldNode = { fieldname: "qty", fieldtype: "Data", label: "Qty" };
const rate: FieldNode = { fieldname: "rate", fieldtype: "Data", label: "Rate" };

function layoutOf(...fields: FieldNode[]): FormLayoutSchema {
  return [{ name: "first_tab", sections: [{ name: "main", columns: [{ fields }] }] }];
}

const table: FieldNode = {
  fieldname: "items",
  fieldtype: "Table",
  label: "Items",
  childFields: [qty, rate],
  childLayout: layoutOf(qty, rate),
};

const patches = columnPatches(
  {
    "items.qty": { meta: { placeholder: "How many" }, override: { reqd: true } },
    "other.qty": { meta: { label: "Not this table" } },
    qty: { meta: { label: "Not a column" } },
  },
  "items"
);

describe("columnPatches", () => {
  it("keeps only the table's own `<table>.<column>` keys, by column", () => {
    expect([...patches.keys()]).toEqual(["qty"]);
  });
});

describe("applyFieldPatch", () => {
  it("merges both halves over what the node had, so one key does not drop another", () => {
    const node: FieldNode = { ...qty, override: { hidden: false }, ui: { props: { size: "sm" } } };
    const patched = applyFieldPatch(node, {
      meta: { label: "Quantity" },
      override: { readOnly: true },
      ui: { ownBox: true },
    });
    expect(patched.label).toBe("Quantity");
    expect(patched.override).toEqual({ hidden: false, readOnly: true });
    expect(patched.ui).toEqual({ props: { size: "sm" }, ownBox: true });
    expect(node.label).toBe("Qty");
  });

  it("returns the node itself with no patch", () => {
    expect(applyFieldPatch(qty, undefined)).toBe(qty);
  });
});

describe("applyColumnPatches", () => {
  it("patches the grid columns and the child layout, and leaves other columns alone", () => {
    const patched = applyColumnPatches(table, patches);
    const [patchedQty, patchedRate] = patched.childFields!;
    expect(patchedQty.placeholder).toBe("How many");
    expect(patchedRate).toBe(rate);
    const dialogQty = patched.childLayout![0].sections[0].columns[0].fields[0];
    expect(dialogQty.override).toEqual({ reqd: true });
  });

  it("patches each layout a `rowLayout` gives", () => {
    const patched = applyColumnPatches({ ...table, rowLayout: () => layoutOf(qty) }, patches);
    const [field] = patched.rowLayout!({ name: "a" })[0].sections[0].columns[0].fields;
    expect(field.placeholder).toBe("How many");
  });

  it("returns the node itself with no patches", () => {
    expect(applyColumnPatches(table, new Map())).toBe(table);
  });
});

describe("a column patch on screen", () => {
  let app: App | undefined;
  let host: HTMLElement | undefined;

  afterEach(() => {
    app?.unmount();
    host?.remove();
  });

  function render(field: FieldNode) {
    host = document.createElement("div");
    document.body.appendChild(host);
    app = createApp({
      render: () =>
        h(TableField, {
          field,
          modelValue: [
            { name: "a", qty: 1 },
            { name: "b", qty: 2 },
          ],
        }),
    });
    app.provide(ResolveFieldKey, () => StubField);
    app.mount(host);
  }

  async function openRow(index: number) {
    const items = host!.querySelectorAll<HTMLElement>('.sticky.right-0 [data-menu-item="Edit"]');
    items[index].dispatchEvent(new Event("click"));
    await import("../FormLayout.vue");
    for (let i = 0; i < 10; i++) {
      await new Promise((resolve) => setTimeout(resolve, 0));
      await nextTick();
    }
  }

  const cells = (selector: string) => [...host!.querySelectorAll<HTMLInputElement>(selector)];

  it("reaches the column's cell in every grid row", () => {
    render(applyColumnPatches(table, patches));
    const qtyCells = cells('.grid-cell input[data-fieldname="qty"]');
    expect(qtyCells).toHaveLength(2);
    for (const cell of qtyCells) {
      expect(cell.placeholder).toBe("How many");
      expect(cell.dataset.reqd).toBe("true");
    }
    expect(cells('.grid-cell input[data-fieldname="rate"]')[0].dataset.reqd).toBe("false");
  });

  it("reaches the field in the row dialog", async () => {
    render(applyColumnPatches(table, patches));
    await openRow(1);
    const [dialogQty] = cells('[data-dialog] input[data-fieldname="qty"]');
    expect(dialogQty.placeholder).toBe("How many");
    expect(dialogQty.dataset.reqd).toBe("true");
  });

  it("reaches the field in a row dialog drawn from a `rowLayout`", async () => {
    render(applyColumnPatches({ ...table, rowLayout: () => layoutOf(qty) }, patches));
    await openRow(0);
    const [dialogQty] = cells('[data-dialog] input[data-fieldname="qty"]');
    expect(dialogQty.placeholder).toBe("How many");
  });
});
