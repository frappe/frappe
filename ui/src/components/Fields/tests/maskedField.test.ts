// A field the server masks for the reader (DocField `mask`) reads its placeholder as plain text.
import { afterEach, describe, expect, it } from "vitest";
import { createApp, h, ref } from "vue";
import type { App } from "vue";
import ReadOnlyField from "../ReadOnlyField.vue";
import { drawsReadValue } from "../readView";
import { DocKey } from "../types";
import { buildLayoutFromMeta, mapField } from "../../FormLayout/buildLayoutFromMeta";
import { resolveFieldConditionals } from "../../FormLayout/resolveLayout";
import { displayValue } from "../../FormLayout/displayValue";
import { resetFormatDefaults, setFormatDefaults } from "../../FormLayout/formatDefaults";
import { rowKind } from "../../SidePanel/rowKinds";
import type { FieldNode, RawMetaField } from "../../FormLayout/types";

let app: App | undefined;
let host: HTMLElement | undefined;

afterEach(() => {
  app?.unmount();
  host?.remove();
  app = host = undefined;
  resetFormatDefaults();
});

function mount(field: FieldNode, value: unknown): HTMLElement {
  host = document.createElement("div");
  document.body.appendChild(host);
  app = createApp({ render: () => h(ReadOnlyField, { field, modelValue: value }) });
  app.provide(DocKey, ref({ [field.fieldname]: value }));
  app.mount(host);
  return host;
}

const fieldsOf = (fields: RawMetaField[], maskedFields?: string[]) =>
  buildLayoutFromMeta(fields, { maskedFields })[0].sections[0].columns[0].fields;

describe("building a masked field", () => {
  it("marks the meta's masked_fields masked and read-only, and leaves the rest alone", () => {
    const [revenue, website] = fieldsOf(
      [
        { fieldname: "annual_revenue", fieldtype: "Currency" },
        { fieldname: "website", fieldtype: "Data" },
      ],
      ["annual_revenue"]
    );
    expect(revenue).toMatchObject({ masked: true, readOnly: true });
    expect(website).toMatchObject({ masked: false, readOnly: false });
  });

  it("reads a field's own masked flag", () => {
    const node = mapField({ fieldname: "closed_date", fieldtype: "Date", masked: 1 }, {});
    expect(node).toMatchObject({ masked: true, readOnly: true });
  });

  it("masks a grid column from its child meta's masked_fields", () => {
    const [table] = buildLayoutFromMeta(
      [{ fieldname: "products", fieldtype: "Table", options: "Product Row" }],
      {
        childMetas: {
          "Product Row": {
            fields: [
              { fieldname: "rate", fieldtype: "Currency", in_list_view: 1 },
              { fieldname: "qty", fieldtype: "Int", in_list_view: 1 },
            ],
            masked_fields: ["rate"],
          },
        },
      }
    )[0].sections[0].columns[0].fields;
    const [rate, qty] = table.childFields!;
    expect(rate.masked).toBe(true);
    expect(qty.masked).toBe(false);
    const dialogRate = table.childLayout![0].sections[0].columns[0].fields[0];
    expect(dialogRate).toMatchObject({ fieldname: "rate", masked: true, readOnly: true });
  });
});

describe("an override on a masked field", () => {
  const masked: FieldNode = { fieldname: "website", fieldtype: "Data", masked: true };

  it("cannot make it editable", () => {
    const resolved = resolveFieldConditionals({ ...masked, override: { readOnly: false } }, {});
    expect(resolved.readOnly).toBe(true);
  });

  it("cannot make it required", () => {
    const resolved = resolveFieldConditionals({ ...masked, override: { reqd: true } }, {});
    expect(resolved.reqd).toBe(false);
  });

  it("can still hide it", () => {
    const resolved = resolveFieldConditionals({ ...masked, override: { hidden: true } }, {});
    expect(resolved.hidden).toBe(true);
  });
});

describe("drawing a masked field", () => {
  it("draws the read view even for a fieldtype with its own, and over a script's control", () => {
    const link: FieldNode = { fieldname: "f", fieldtype: "Link", masked: true, readOnly: true };
    expect(drawsReadValue(link)).toBe(true);
    expect(drawsReadValue({ ...link, ui: { component: {} as any } })).toBe(true);
  });

  const cases: [string, string | undefined, string][] = [
    ["Currency", undefined, "XXXXXXXX"],
    ["Date", undefined, "XX-XX-XXXX"],
    ["Datetime", undefined, "XX-XX-XXXX XX:XX"],
    ["Int", undefined, "XXXXXXXX"],
    ["Data", "Email", "XXXXXX@example.com"],
    ["Data", "URL", "XXXXXXXX"],
    ["Phone", undefined, "+91XXXXXX"],
  ];
  for (const [fieldtype, options, value] of cases) {
    it(`shows a masked ${options ?? fieldtype} as the server's placeholder`, () => {
      setFormatDefaults({ number_format: "#,###.##", currency: "INR" });
      const field: FieldNode = { fieldname: "f", fieldtype, options, masked: true, readOnly: true };
      const el = mount(field, value);
      expect(el.querySelector("[data-slot='read-value']")?.textContent?.trim()).toBe(value);
      expect(el.querySelector("a, input, button")).toBeNull();
    });
  }

  it("formats the empty value the server leaves unmasked", () => {
    setFormatDefaults({ number_format: "#,###.##", currency: "INR" });
    const field: FieldNode = { fieldname: "f", fieldtype: "Currency", masked: true };
    expect(displayValue(null, field)).toBe("");
    expect(displayValue(0, field, { currency: "INR", numberFormat: "#,###.##" })).toBe("₹ 0.00");
    expect(displayValue("XXXXXXXX", field)).toBe("XXXXXXXX");
  });

  it("gives a masked side panel row the plain one-line kind", () => {
    const kind = rowKind({ fieldname: "f", fieldtype: "Check", masked: true });
    expect(kind).toMatchObject({ inPlace: false, heavy: false, chips: false, multiline: false });
  });
});
