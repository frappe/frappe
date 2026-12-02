// Every fieldtype a Frappe DocField can hold resolves through the registry; the ones with
// no control of their own are listed, so a new fieldtype or a new control shows up here.
import { describe, expect, it } from "vitest";
import { defineComponent, effectScope } from "vue";
import docfield from "../../../../../frappe/core/doctype/docfield/docfield.json";
import { getFieldComponent, getFieldTypes, registerFieldType } from "../fieldTypes";
import TextField from "../TextField.vue";

const FIELDTYPES: string[] = docfield.fields
  .find((field) => field.fieldname === "fieldtype")!
  .options!.split("\n");

// Containers: FormLayout draws them as tabs, sections and columns, never as a control.
const LAYOUT = ["Column Break", "Section Break", "Tab Break", "Fold"];

// Value fieldtypes with no control yet: they draw as a one-line text input.
const FALLS_BACK_TO_TEXT = [
  "Attachment Gallery",
  "Barcode",
  "Icon",
  "Signature",
  "Text Editor",
  "Vue Component",
];

// Text-shaped fieldtypes that TextField draws on purpose.
const TEXT = ["Data", "Read Only"];

describe("the fieldtype registry", () => {
  it("draws only the listed fieldtypes with the text fallback", () => {
    const fallbacks = FIELDTYPES.filter(
      (fieldtype) => getFieldComponent(fieldtype) === TextField && !TEXT.includes(fieldtype)
    );
    expect(fallbacks.sort()).toEqual([...LAYOUT, ...FALLS_BACK_TO_TEXT].sort());
  });

  it("resolves every fieldtype to a component", () => {
    for (const fieldtype of FIELDTYPES) expect(getFieldComponent(fieldtype)).toBeTruthy();
  });

  it("lists exactly the fieldtypes that do not fall back", () => {
    const listed = new Set(getFieldTypes());
    const fallbacks = new Set([...LAYOUT, ...FALLS_BACK_TO_TEXT]);
    expect(FIELDTYPES.filter((fieldtype) => listed.has(fieldtype) === fallbacks.has(fieldtype))).toEqual([]);
  });

  it("lists an app's fieldtype while its scope lives, and drops it after", () => {
    const scope = effectScope();
    scope.run(() => registerFieldType("Signature", defineComponent({}), { global: false }));
    expect(getFieldTypes()).toContain("Signature");
    scope.stop();
    expect(getFieldTypes()).not.toContain("Signature");
  });
});
