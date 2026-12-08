import type { Sort } from "./types";

/** How a field's values order, which picks the words for its sort direction. */
export type SortKind = "date" | "number" | "text";

const DATE_FIELDTYPES = new Set(["Date", "Datetime", "Time"]);
const NUMBER_FIELDTYPES = new Set([
  "Int",
  "Float",
  "Currency",
  "Percent",
  "Rating",
  "Duration",
]);
/** Standard fields with no Meta row that still sort as dates. */
const DATE_STANDARD_FIELDS = new Set(["creation", "modified"]);

const WORDS: Record<SortKind, Record<Sort["direction"], string>> = {
  date: { desc: "Newest first", asc: "Oldest first" },
  number: { desc: "Highest first", asc: "Lowest first" },
  text: { asc: "A → Z", desc: "Z → A" },
};

export function getSortKind(fieldname: string, fieldtype?: string): SortKind {
  if (
    DATE_STANDARD_FIELDS.has(fieldname) ||
    DATE_FIELDTYPES.has(fieldtype ?? "")
  )
    return "date";
  if (NUMBER_FIELDTYPES.has(fieldtype ?? "")) return "number";
  return "text";
}

/** A new sort starts newest or highest first for dates and numbers, A → Z for text. */
export function getDefaultDirection(kind: SortKind): Sort["direction"] {
  return kind === "text" ? "asc" : "desc";
}

/** The direction words for a kind, the default direction first. */
export function getDirectionOptions(
  kind: SortKind
): { label: string; value: Sort["direction"] }[] {
  const first = getDefaultDirection(kind);
  const second = first === "asc" ? "desc" : "asc";
  return [first, second].map((value) => ({ label: WORDS[kind][value], value }));
}
