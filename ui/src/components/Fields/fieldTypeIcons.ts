import type { FieldMeta } from "./types";

// The same map desk v2's DocType editor draws its field types with.
const ICONS: Record<string, string> = {
  Data: "lucide-type",
  Email: "lucide-mail",
  "Small Text": "lucide-text",
  Text: "lucide-text",
  "Long Text": "lucide-text",
  "Text Editor": "lucide-pilcrow",
  "Markdown Editor": "lucide-pilcrow",
  "HTML Editor": "lucide-file-code",
  Code: "lucide-code",
  Password: "lucide-key-round",
  Phone: "lucide-phone",
  Int: "lucide-hash",
  "Long Int": "lucide-hash",
  Float: "lucide-hash",
  Currency: "lucide-banknote",
  Percent: "lucide-percent",
  Rating: "lucide-star",
  Duration: "lucide-timer",
  Check: "lucide-square-check",
  Select: "lucide-list",
  Autocomplete: "lucide-list",
  Color: "lucide-palette",
  Date: "lucide-calendar",
  Datetime: "lucide-calendar-clock",
  Time: "lucide-clock",
  Link: "lucide-link",
  "Dynamic Link": "lucide-link-2",
  Table: "lucide-table",
  "Table MultiSelect": "lucide-tags",
  Attach: "lucide-paperclip",
  "Attach Image": "lucide-image",
  Signature: "lucide-pen-line",
  Geolocation: "lucide-map-pin",
  JSON: "lucide-braces",
  "Read Only": "lucide-lock",
  HTML: "lucide-code-xml",
  Barcode: "lucide-barcode",
};

/** The `lucide-*` icon for a field's type; a Data field's Email or Phone option names its own. */
export function fieldTypeIcon(
  field: Pick<FieldMeta, "fieldtype" | "options">
): string {
  const name =
    field.fieldtype === "Data" &&
    (field.options === "Email" || field.options === "Phone")
      ? field.options
      : field.fieldtype;
  return ICONS[name] ?? "lucide-type";
}
