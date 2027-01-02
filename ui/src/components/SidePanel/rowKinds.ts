import { isSummaryField } from "../FormLayout/displayValue";
import type { FieldNode } from "../FormLayout/types";

/** These act on one click in the box, with no editor to open or leave. */
const IN_PLACE = [
  "Check",
  "Rating",
  "Color",
  "Attach",
  "Attach Image",
  "Geolocation",
  "Signature",
  "Attachment Gallery",
];

/** These keep the summary read views, yet edit in their row like Long Text. */
const TEXT_EDITORS = ["Text Editor", "Markdown Editor"];

const MULTILINE = ["Small Text", "Text", "Long Text", ...TEXT_EDITORS];

/** The controls that take `panel`: the row draws their error text. Any other draws its own. */
const PANEL_FIELDTYPES = [
  "Data",
  "Small Text",
  "Text",
  "Long Text",
  "Table MultiSelect",
  "Int",
  "Float",
  "Currency",
  "Percent",
  "Phone",
  "Duration",
  "Password",
  "Barcode",
  ...TEXT_EDITORS,
  ...IN_PLACE,
  "Link",
  "Dynamic Link",
  "Select",
  "Autocomplete",
  "Date",
  "Datetime",
  "Time",
];

/** How a side panel row draws and opens one field. A masked field draws its placeholder as one line. */
export function rowKind(field: FieldNode) {
  if (field.masked) return rowKind({ ...field, masked: false, fieldtype: "Data", ui: undefined });
  const own = !!field.ui?.component;
  const inPlace = !own && IN_PLACE.includes(field.fieldtype);
  const textEditor = TEXT_EDITORS.includes(field.fieldtype);
  return {
    inPlace,
    textEditor,
    /** A heavy field: its row reads one summary line and opens elsewhere when the host has a place for it. */
    heavy:
      isSummaryField(field.fieldtype) &&
      !inPlace &&
      !textEditor &&
      field.fieldtype !== "Image",
    multiline: MULTILINE.includes(field.fieldtype),
    chips: field.fieldtype === "Table MultiSelect",
    drawsErrorText: own || !PANEL_FIELDTYPES.includes(field.fieldtype),
    /** Only a script's own control draws bare: a stock one draws a ghost input that needs the box. */
    bare: own && !!field.ui?.ownBox,
  };
}
