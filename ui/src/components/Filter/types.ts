/** A precise, fieldtype-aware condition on a doctype field, set through the
 *  Filter control. A list's narrowing is a list of Filters. See CONTEXT.md
 *  ("Filter"). */
export interface Filter {
  fieldname: string;
  operator: FilterOperator;
  value: FilterValue;
  /** The field's Meta the control renders the row from; optional for the pure
   *  wire helpers, populated by the control. */
  field?: FilterField;
}

/** The operators a Filter condition can use, in CRM's vocabulary (the UI form,
 *  not the Frappe wire form — `serializeFilters` maps these to wire operators). */
export type FilterOperator =
  | "equals"
  | "not equals"
  | "like"
  | "not like"
  | "in"
  | "not in"
  | "is"
  | "is not"
  | "<"
  | ">"
  | "<="
  | ">="
  | "between"
  | "timespan";

/** A condition's value: a scalar, a list (`in`/`not in`), or a `[from, to]`
 *  pair (`between`). */
export type FilterValue = string | boolean | string[];

/** A filterable field offered by the control, derived from doctype Meta. Shape
 *  mirrors CRM's `get_filterable_fields` rows (`value === fieldname`) so existing
 *  hosts drop in unchanged. See CONTEXT.md ("Field Options"). */
export interface FilterField {
  label: string;
  value: string;
  fieldname: string;
  fieldtype: string;
  options?: string;
}

/** A field the host filters on itself, with no Meta field behind it. */
export type FilterFieldDeclaration = Omit<FilterField, "value">;

/** Props for `<Filter>`. The conditions are a separate `v-model` (`Filter[]`). */
export interface FilterProps {
  /** Doctype whose Meta drives the filterable fields and per-fieldtype operators. */
  doctype: string;
  /** The fields offered, in this order. A string names a Meta field. A
   *  declaration adds a field the host resolves itself when it reads the wire
   *  filters. Omit it to offer every filterable Meta field. */
  fields?: (string | FilterFieldDeclaration)[];
  /** Which edge of the button the popover and the field picker line up with. Defaults to `end`,
   *  for a button in a right-hand toolbar. */
  align?: "start" | "end";
  /** User links offer `@me`, the current user. Only for an app whose list query
   *  resolves "@me" to the session user (CRM's does); Frappe's own does not. */
  currentUserOption?: boolean;
}
