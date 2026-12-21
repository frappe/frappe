import type { RawMetaField } from "../FormLayout/types";
import type { FilterField, FilterFieldDeclaration } from "./types";

/** Fieldtypes a doctype can be filtered on. A port of the `allowed_fieldtypes`
 *  whitelist in CRM's `crm.api.doc.get_filterable_fields`. */
const FILTERABLE_FIELDTYPES = new Set([
  "Autocomplete",
  "Check",
  "Data",
  "Float",
  "Int",
  "Currency",
  "Dynamic Link",
  "Link",
  "Long Text",
  "Select",
  "Small Text",
  "Text Editor",
  "Text",
  "Duration",
  "Rating",
  "Date",
  "Datetime",
]);

/** The standard column holding a record's assignees, as a JSON list of user IDs. */
export const ASSIGNED_TO = "_assign";

/** Standard fields every doctype can be filtered on, prepended ahead of the
 *  meta fields. Mirrors the `standard_fields` list in `get_filterable_fields`. */
const STANDARD_FIELDS: ReadonlyArray<
  Pick<RawMetaField, "fieldname" | "fieldtype" | "label" | "options">
> = [
  { fieldname: "name", fieldtype: "Link", label: "Name", options: undefined },
  {
    fieldname: "owner",
    fieldtype: "Link",
    label: "Created By",
    options: "User",
  },
  {
    fieldname: "modified_by",
    fieldtype: "Link",
    label: "Last Updated By",
    options: "User",
  },
  { fieldname: "_user_tags", fieldtype: "Data", label: "Tags" },
  { fieldname: "_liked_by", fieldtype: "Data", label: "Like" },
  // A Text column, so it keeps text operators; `options` says its values are
  // users, so the value input picks one.
  {
    fieldname: ASSIGNED_TO,
    fieldtype: "Text",
    label: "Assigned To",
    options: "User",
  },
  { fieldname: "creation", fieldtype: "Datetime", label: "Created On" },
  { fieldname: "modified", fieldtype: "Datetime", label: "Last Updated On" },
];

const toFilterField = (
  f: Pick<RawMetaField, "fieldname" | "fieldtype" | "label" | "options">
): FilterField => ({
  label: f.label ?? f.fieldname,
  value: f.fieldname,
  fieldname: f.fieldname,
  fieldtype: f.fieldtype,
  options: f.options,
});

/**
 * Derive a doctype's filterable Field Options from its Meta fields, client-side.
 * A pure port of `crm.api.doc.get_filterable_fields`: prepend the standard
 * fields, keep only filterable fieldtypes, and stamp `label`/`value`/`fieldname`
 * onto each. The server's per-controller `restricted_fields` hook has no
 * client-side equivalent and is not applied here.
 *
 * `doctype` is the doctype being filtered; it backs the `name` standard field's
 * Link target (`options`), so an `equals`/`in` filter on Name searches the
 * doctype's own records — matching the server's `"options": doctype`.
 */
export function getFilterableFields(
  fields: RawMetaField[],
  doctype: string
): FilterField[] {
  const standardFields = STANDARD_FIELDS.map((f) =>
    f.fieldname === "name" ? { ...f, options: doctype } : f
  );
  return [...standardFields, ...fields]
    .filter((f) => FILTERABLE_FIELDTYPES.has(f.fieldtype))
    .map(toFilterField);
}

/** Narrow the Meta-derived fields to the host's `fields` prop, in its order. A
 *  name missing from Meta is dropped; a declaration is offered as given. */
export function pickFilterFields(
  available: FilterField[],
  fields?: (string | FilterFieldDeclaration)[]
): FilterField[] {
  if (!fields) return available;
  return fields.flatMap((field) => {
    if (typeof field !== "string") return [{ ...field, value: field.fieldname }];
    const found = available.find((f) => f.fieldname === field);
    return found ? [found] : [];
  });
}
