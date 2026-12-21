import { ASSIGNED_TO } from "./getFilterableFields";
import type { Filter, FilterField, FilterOperator, FilterValue } from "./types";

/** One Frappe wire condition: a `[fieldname, operator, value]` triple. */
export type WireFilter = [string, string, unknown];

/** The Frappe wire form of a list's narrowing: a list of `[fieldname, operator,
 *  value]` conditions. A list (not a fieldname-keyed dict) so the same field can
 *  carry more than one condition — e.g. `amount > 100 AND amount < 500`. The
 *  serialized form of a list of Filters. */
export type WireFilters = WireFilter[];

/** Maps a Filter's UI operator to its Frappe wire operator. Ported from CRM's
 *  `operatorMap`. */
const WIRE_OPERATOR: Record<FilterOperator, string> = {
  is: "is",
  "is not": "is not",
  in: "in",
  "not in": "not in",
  equals: "=",
  "not equals": "!=",
  like: "LIKE",
  "not like": "NOT LIKE",
  ">": ">",
  "<": "<",
  ">=": ">=",
  "<=": "<=",
  between: "between",
  timespan: "timespan",
};

/** Coerce a condition's value into its wire shape. Ported from CRM's
 *  `transformIn`: `like` operators get `%`-wrapped, a number too (a Number
 *  quick filter types 50, and `LIKE 50` misses a stored 50.000). */
function toWireValue(operator: FilterOperator, value: FilterValue): unknown {
  const isBareText = typeof value === "string" && !value.includes("%");
  if (operator.includes("like") && (isBareText || typeof value === "number")) {
    return `%${value}%`;
  }
  if (operator === "in" || operator === "not in") {
    // Option fields supply a ready array (MultiSelect); free-text fields a
    // comma string to split.
    if (Array.isArray(value)) return value;
    if (typeof value === "string")
      return value
        .split(",")
        .map((v) => v.trim())
        .filter(Boolean);
  }
  return value;
}

/** Maps a Frappe wire operator back to a Filter's UI operator. The inverse of
 *  {@link WIRE_OPERATOR}; ported from CRM's `oppositeOperatorMap`. */
const UI_OPERATOR: Record<string, FilterOperator> = {
  is: "is",
  "is not": "is not",
  in: "in",
  "not in": "not in",
  "=": "equals",
  "!=": "not equals",
  equals: "equals",
  LIKE: "like",
  "NOT LIKE": "not like",
  ">": ">",
  "<": "<",
  ">=": ">=",
  "<=": "<=",
  between: "between",
  timespan: "timespan",
};

/**
 * Parse a Frappe wire filter list back into a list of Filters, the inverse of
 * {@link serializeFilters}. A `[fieldname, operator, value]` triple maps the
 * wire operator back to its UI form (a Check field's `=`-boolean surfaces as a
 * `Yes`/`No` equals, and an Assigned To `%<user>%` loses its `%` so the user
 * picker gets the user ID). Conditions whose field is absent from `fields` are dropped
 * (the control can't render a row without Meta). Order is preserved, so two
 * conditions on the same field round-trip as two rows.
 */
export function parseFilters(
  fields: FilterField[],
  wire: WireFilters
): Filter[] {
  const byName = new Map(fields.map((f) => [f.fieldname, f]));
  const conditions: Filter[] = [];
  for (const [fieldname, wireOperator, raw] of wire) {
    const field = byName.get(fieldname);
    if (!field) continue;
    let operator: FilterOperator;
    let value: FilterValue;
    if (field.fieldtype === "Check" && typeof raw === "boolean") {
      operator = "equals";
      value = raw ? "Yes" : "No";
    } else {
      operator = UI_OPERATOR[wireOperator];
      value = (fieldname === ASSIGNED_TO ? bareMember(raw) : raw) as FilterValue;
    }
    conditions.push({ field, fieldname, operator, value });
  }
  return conditions;
}

/**
 * Serialize a list of Filters into the Frappe wire filter list. Each condition
 * becomes a `[fieldname, wireOperator, value]` triple (an `equals` uses `=`; a
 * Check `Yes`/`No` becomes a boolean). The list form — rather than CRM's
 * fieldname-keyed dict — lets the same field appear in more than one condition.
 * A condition with no value yet is left out, so picking a field narrows nothing
 * until the user gives it a value.
 */
export function serializeFilters(conditions: Filter[]): WireFilters {
  return conditions.filter(hasValue).map((c) => {
    if (c.operator === "equals") {
      const value =
        c.value === "Yes" ? true : c.value === "No" ? false : c.value;
      return [c.fieldname, "=", value];
    }
    return [
      c.fieldname,
      WIRE_OPERATOR[c.operator],
      toWireValue(c.operator, c.value),
    ];
  });
}

/** `%<user>%` → `<user>`; `serializeFilters` wraps it again. A value with
 *  wildcards inside stays as stored. */
function bareMember(raw: unknown): unknown {
  if (typeof raw !== "string" || !/^%[^%]+%$/.test(raw)) return raw;
  return raw.slice(1, -1);
}

function hasValue(condition: Filter): boolean {
  const value = condition.value as FilterValue | null | undefined;
  if (Array.isArray(value)) return value.length > 0;
  return value !== "" && value != null;
}
