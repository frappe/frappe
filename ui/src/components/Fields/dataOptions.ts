import type { FieldMeta } from "./types";

/** A Data field whose options say Email. */
export function isEmailField(field: FieldMeta): boolean {
  return field.fieldtype === "Data" && field.options === "Email";
}
