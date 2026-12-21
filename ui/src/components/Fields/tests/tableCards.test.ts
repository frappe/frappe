// Below 640px a Table field draws a card per row and edits a row in a bottom sheet; above it, the
// grid and its dialog. `Grid` itself never changes.
import { afterEach, describe, expect, it, vi } from "vitest";
import { createApp, defineComponent, h, nextTick, ref } from "vue";
import type { App } from "vue";

const phone = ref(true);
vi.mock("../../../composables/usePhone", () => ({ usePhone: () => phone }));

vi.mock("frappe-ui", async (importOriginal) => {
  const real = (await importOriginal()) as Record<string, unknown>;
  const sheet = (marker: string) =>
    defineComponent({
      props: { open: { type: Boolean, default: false }, title: String },
      emits: ["update:open"],
      setup: (props, { slots }) => () =>
        props.open ? h("div", { [marker]: "", "data-title": props.title }, slots.default?.()) : null,
    });
  return {
    ...real,
    ...(await import("../../Grid/tests/menuStubs")),
    Dialog: sheet("data-dialog"),
    BottomSheet: sheet("data-sheet"),
  };
});

// FormLayout's FormLayoutTabs paint nothing here; a passthrough renders every panel.
vi.mock("../../FormLayout/FormLayoutTabs.vue", () => ({
  default: defineComponent({
    props: { tabs: { type: Array, default: () => [] } },
    setup: (props, { slots }) => () =>
      h("div", (props.tabs as any[]).map((tab) => slots["tab-panel"]?.({ tab }))),
  }),
}));

vi.mock("../../FormLayout/useFieldTypes", () => ({
  useFieldTypes: () => ({ resolve: () => StubField }),
}));

import TableField from "../TableField.vue";
import FormLayoutColumn from "../../FormLayout/FormLayoutColumn.vue";
import { ResolveFieldKey } from "../../FormLayout/types";
import { CommitKey, DocKey, FieldErrorsKey, fieldErrorKey } from "../types";
import { rowKey } from "../rowIdentity";
import type { CommitChannel, FieldError } from "../types";
import type { FormLayoutSchema } from "../../FormLayout/types";

const StubField = defineComponent({
  props: { field: { type: Object, required: true }, modelValue: null },
  emits: ["update:modelValue", "change"],
  setup(props, { emit }) {
    return () =>
      h("input", {
        "data-fieldname": props.field.fieldname,
        readOnly: !!props.field.readOnly,
        value: props.modelValue ?? "",
        onInput: (event: any) => emit("update:modelValue", event.target.value),
      });
  },
});

const childFields = [
  { fieldname: "product", fieldtype: "Data", label: "Product" },
  { fieldname: "qty", fieldtype: "Int", label: "Qty" },
  { fieldname: "rate", fieldtype: "Data", label: "Rate" },
  { fieldname: "billed", fieldtype: "Check", label: "Billed" },
  { fieldname: "notes", fieldtype: "Data", label: "Notes" },
];

const ROWS = () => [
  { name: "r1", product: "Pen", qty: 2, rate: "10", billed: 1, notes: "blue" },
  { name: "r2", product: "Ink", qty: 1, rate: "5", billed: 0, notes: "" },
];

let app: App | undefined;
let host: HTMLElement | undefined;

afterEach(() => {
  app?.unmount();
  host?.remove();
  app = undefined;
  phone.value = true;
});

/** The table as a form holds it: a model write comes back as the new rows. */
function render(
  initial: Record<string, any>[],
  table: Record<string, unknown> = {},
  errors?: Record<string, FieldError>
) {
  const rows = ref(initial);
  const changed: { row: any; change: string }[] = [];
  const changes: Record<string, any>[][] = [];
  // The order a consumer hears things in, and whether a changed row is in the rows it holds.
  const events: string[] = [];
  const holds = (key: string) => rows.value.some((row) => rowKey(row) === key);
  const channel: CommitChannel = {
    pending: () => {},
    commit: () => {},
    discard: () => {},
    rowChanged: (row, change) => {
      changed.push({ row, change });
      events.push(`${change} ${holds(row.key) ? "in" : "out"}`);
    },
  };
  host = document.createElement("div");
  document.body.appendChild(host);
  app = createApp({
    render: () =>
      h(TableField, {
        field: {
          fieldname: "items",
          fieldtype: "Table",
          label: "Items",
          childFields,
          ...table,
        },
        modelValue: rows.value,
        "onUpdate:modelValue": (next: any) => {
          events.push("rows");
          rows.value = next;
        },
        onChange: (next: any) => {
          events.push("change");
          changes.push(next);
        },
      }),
  });
  app.provide(ResolveFieldKey, () => StubField);
  app.provide(CommitKey, channel);
  if (errors) app.provide(FieldErrorsKey, ref(errors));
  app.mount(host);
  return { rows, changed, changes, events };
}

async function flush() {
  await import("../../FormLayout/FormLayout.vue");
  for (let i = 0; i < 10; i++) {
    await new Promise((resolve) => setTimeout(resolve, 0));
    await nextTick();
  }
}

const cards = () => [...host!.querySelectorAll<HTMLElement>("[data-table-card]")];
const rowSheet = () => document.body.querySelector<HTMLElement>("[data-row-sheet]");
const sheetTitle = () => rowSheet()!.closest("[data-sheet]")!.getAttribute("data-title");
const sheetInput = (fieldname: string) =>
  rowSheet()!.querySelector<HTMLInputElement>(`input[data-fieldname="${fieldname}"]`);

/** A read-only field in the sheet draws its value, not its control. */
function readValue(fieldname: string) {
  expect(sheetInput(fieldname)).toBeNull();
  const field = rowSheet()!.querySelector(`[data-fieldname="${fieldname}"]`);
  return field?.querySelector('[data-slot="read-value"]')?.textContent?.trim();
}

function type(fieldname: string, value: string) {
  const input = sheetInput(fieldname)!;
  input.value = value;
  input.dispatchEvent(new Event("input"));
}

function button(label: string, root: ParentNode = document.body) {
  return [...root.querySelectorAll<HTMLElement>("button")].find(
    (el) => el.textContent?.trim() === label
  );
}

async function openCard(index: number) {
  cards()[index].click();
  await flush();
}

/** Picks an item in the open row's ⋯ menu, which is a sheet on a phone. */
async function rowAction(label: string) {
  rowSheet()!.querySelector<HTMLElement>('[aria-label="Row Actions"]')!.click();
  await flush();
  button(label, document.body.querySelector("[data-action-menu-sheet]")!)!.click();
  await flush();
}

describe("Table field on a phone", () => {
  it("draws cards on a phone and the grid on a computer", async () => {
    render(ROWS());
    await flush();
    expect(cards()).toHaveLength(2);
    expect(host!.querySelector(".grid-row")).toBeNull();

    phone.value = false;
    await flush();
    expect(cards()).toHaveLength(0);
    expect(host!.querySelectorAll(".grid-row")).toHaveLength(2);
  });

  it("titles a card with the first column and pairs the next three", async () => {
    render(ROWS());
    await flush();
    const card = cards()[0];
    expect(card.textContent).toContain("Pen");
    expect(card.textContent).toContain("#1");
    expect(card.textContent).toContain("Qty");
    expect(card.textContent).toContain("Billed");
    expect(card.textContent).toContain("Yes");
    expect(card.textContent).not.toContain("Notes");
  });

  it("opens the tapped row in a sheet, which writes through to the row", async () => {
    const { rows } = render(ROWS());
    await openCard(1);
    expect(document.body.querySelector("[data-dialog]")).toBeNull();
    expect(sheetInput("product")!.value).toBe("Ink");

    sheetInput("product")!.value = "Nib";
    sheetInput("product")!.dispatchEvent(new Event("input"));
    expect(rows.value[1].product).toBe("Nib");
  });

  it("adds a row and opens its sheet", async () => {
    const { rows, changed, changes } = render(ROWS());
    await flush();
    button("Add Row", host!)!.click();
    await flush();
    expect(rows.value).toHaveLength(3);
    expect(changes).toEqual([rows.value]);
    expect(changed.at(-1)).toEqual({
      row: { parentfield: "items", key: expect.stringMatching(/^new:/) },
      change: "add",
    });
    expect(sheetTitle()).toBe("Items — Row 3");
  });

  it("inserts a row below the open one and moves the sheet to it", async () => {
    const { rows } = render(ROWS());
    await openCard(0);
    await rowAction("Insert Below");
    expect(rows.value.map((row) => row.product)).toEqual(["Pen", "", "Ink"]);
    expect(sheetTitle()).toBe("Items — Row 2");
    type("product", "Nib");
    expect(rows.value[1].product).toBe("Nib");
  });

  it("duplicates the open row below it", async () => {
    const { rows } = render(ROWS());
    await openCard(0);
    await rowAction("Duplicate");
    expect(rows.value.map((row) => row.product)).toEqual(["Pen", "Pen", "Ink"]);
    expect(rows.value[1].name).toBeUndefined();
    expect(sheetTitle()).toBe("Items — Row 2");
    type("product", "Nib");
    expect(rows.value.map((row) => row.product)).toEqual(["Pen", "Nib", "Ink"]);
  });

  it("moves the open row and keeps the sheet on it", async () => {
    const { rows, changed, changes } = render(ROWS());
    await openCard(1);
    await rowAction("Move Up");
    expect(rows.value.map((row) => row.product)).toEqual(["Ink", "Pen"]);
    expect(sheetTitle()).toBe("Items — Row 1");
    expect(sheetInput("product")!.value).toBe("Ink");

    await rowAction("Move Down");
    expect(rows.value.map((row) => row.product)).toEqual(["Pen", "Ink"]);
    expect(sheetTitle()).toBe("Items — Row 2");
    type("product", "Nib");
    expect(rows.value.map((row) => row.product)).toEqual(["Pen", "Nib"]);
    expect(changes).toHaveLength(2);
    expect(changed).toEqual([]);
  });

  it("deletes the open row and closes the sheet", async () => {
    const { rows, changed, changes } = render(ROWS());
    await openCard(0);
    rowSheet()!.querySelector<HTMLElement>("[data-row-delete]")!.click();
    await flush();
    expect(rows.value.map((row) => row.product)).toEqual(["Ink"]);
    expect(changes).toEqual([rows.value]);
    expect(changed).toEqual([{ row: { parentfield: "items", key: "name:r1" }, change: "remove" }]);
    expect(rowSheet()).toBeNull();
  });

  // As the grid does: the rows move first, so a `rowChanged` handler finds an added row in them
  // and no longer finds a removed one; `change` comes last.
  describe("reports a row change in the grid's order", () => {
    it("on Add Row", async () => {
      const { events } = render(ROWS());
      await flush();
      button("Add Row", host!)!.click();
      await flush();
      expect(events).toEqual(["rows", "add in", "change"]);
    });

    it.each(["Insert Below", "Duplicate"])("on %s", async (label) => {
      const { events } = render(ROWS());
      await openCard(0);
      await rowAction(label);
      expect(events).toEqual(["rows", "add in", "change"]);
    });

    it("on Delete", async () => {
      const { events } = render(ROWS());
      await openCard(0);
      rowSheet()!.querySelector<HTMLElement>("[data-row-delete]")!.click();
      await flush();
      expect(events).toEqual(["rows", "remove out", "change"]);
    });

    it("which is the order the grid reports in on a computer", async () => {
      phone.value = false;
      const { events } = render(ROWS());
      await flush();
      button("Add Row", host!)!.click();
      await flush();
      host!.querySelector<HTMLElement>('[aria-label="Select all"]')!.click();
      await flush();
      button("Delete (3)", host!)!.click();
      await flush();
      expect(events).toEqual([
        ...["rows", "add in", "change"],
        ...["rows", "remove out", "remove out", "remove out", "change"],
      ]);
    });
  });

  it("closes on Done", async () => {
    render(ROWS());
    await openCard(0);
    button("Done", rowSheet()!)!.click();
    await flush();
    expect(rowSheet()).toBeNull();
  });

  it("leaves out what the table forbids", async () => {
    render(ROWS(), { cannotAddRows: true, cannotDeleteRows: true });
    await openCard(0);
    expect(button("Add Row", host!)).toBeUndefined();
    expect(rowSheet()!.querySelector("[data-row-delete]")).toBeNull();
    rowSheet()!.querySelector<HTMLElement>('[aria-label="Row Actions"]')!.click();
    await flush();
    const menu = document.body.querySelector("[data-action-menu-sheet]")!;
    expect(button("Insert Below", menu)).toBeUndefined();
    expect(button("Move Down", menu)).toBeDefined();
  });

  it("shows a read-only table's rows with Done only", async () => {
    render(ROWS(), { readOnly: true });
    await openCard(0);
    expect(button("Add Row", host!)).toBeUndefined();
    expect(rowSheet()!.querySelector('[aria-label="Row Actions"]')).toBeNull();
    expect(rowSheet()!.querySelector("[data-row-delete]")).toBeNull();
    expect(readValue("product")).toBe("Pen");
  });

  it.each([true, false])("edits in the sheet with Editable Grid %s", async (editableGrid) => {
    render(ROWS(), { editableGrid });
    await openCard(0);
    expect(sheetInput("product")!.readOnly).toBe(false);
  });

  it("takes a page script's column overrides into the card and the sheet", async () => {
    const overridden = childFields.map((f) =>
      f.fieldname === "qty" ? { ...f, override: { hidden: true } } : f
    );
    const childLayout: FormLayoutSchema = [
      {
        name: "row",
        sections: [
          {
            name: "main",
            columns: [
              {
                name: "c1",
                fields: overridden.map((f) =>
                  f.fieldname === "rate" ? { ...f, override: { readOnly: true } } : f
                ),
              },
            ],
          },
        ],
      },
    ];
    render(ROWS(), { childFields: overridden, childLayout });
    await flush();
    expect(cards()[0].textContent).not.toContain("Qty");
    expect(cards()[0].textContent).toContain("Notes");

    await openCard(0);
    expect(sheetInput("qty")).toBeNull();
    expect(readValue("rate")).toBe("10");
  });

  it("drops a column hidden for its row from that card", async () => {
    const dependent = childFields.map((f) =>
      f.fieldname === "rate" ? { ...f, dependsOn: "eval:doc.billed" } : f
    );
    render(ROWS(), { childFields: dependent });
    await flush();
    expect(cards()[0].textContent).toContain("Rate");
    expect(cards()[1].textContent).not.toContain("Rate");
  });

  it("marks a card whose row has an error", async () => {
    const key = fieldErrorKey({ parentfield: "items", key: "name:r2", fieldname: "qty" });
    render(ROWS(), {}, { [key]: "Qty is required" });
    await flush();
    expect(cards()[0].getAttribute("aria-invalid")).toBeNull();
    expect(cards()[1].getAttribute("aria-invalid")).toBe("true");
  });

  it("does not mark a card for an error on a field hidden in its row", async () => {
    const dependent = childFields.map((f) =>
      f.fieldname === "rate" ? { ...f, dependsOn: "eval:doc.billed" } : f
    );
    const key = fieldErrorKey({ parentfield: "items", key: "name:r2", fieldname: "rate" });
    render(ROWS(), { childFields: dependent }, { [key]: "Rate is required" });
    await flush();
    expect(cards()[1].getAttribute("aria-invalid")).toBeNull();
  });
});

describe("stacked form columns", () => {
  function mountColumn(hidden: boolean) {
    host = document.createElement("div");
    app = createApp({
      render: () =>
        h(FormLayoutColumn, {
          column: {
            name: "c1",
            fields: [{ fieldname: "a", fieldtype: "Data", label: "A", hidden }],
          },
        }),
    });
    app.provide(ResolveFieldKey, () => StubField);
    app.provide(DocKey, ref({}));
    app.mount(host);
    return host.querySelector<HTMLElement>(".column")!;
  }

  it("draws nothing below sm for a column with no shown field", () => {
    expect(mountColumn(true).className).toContain("hidden sm:flex");
  });

  it("keeps a column with a shown field", () => {
    const column = mountColumn(false);
    expect(column.classList.contains("flex")).toBe(true);
    expect(column.classList.contains("hidden")).toBe(false);
  });
});
