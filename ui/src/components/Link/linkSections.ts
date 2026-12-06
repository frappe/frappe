import type { LinkGroup, LinkOption } from "./types";

/** One section's search: its label and its own filters within the field's; the field's win on a clash. */
export interface LinkSection {
  label: string;
  filters: Record<string, unknown>;
}

/** A section with the options it shows, as frappe-ui's Combobox groups them. */
export interface LinkSectionOptions {
  key: number;
  group: string;
  options: LinkOption[];
}

/**
 * The searches a grouped Link runs, one per group in order; `null` draws the flat list:
 * without groups, or when the field's filters are not a plain object to merge into.
 */
export function linkSections(filters: unknown, groups?: LinkGroup[]): LinkSection[] | null {
  if (!groups?.length) return null;
  const base = plainFilters(filters);
  if (!base) return null;
  return groups.map((group) => ({
    label: group.label,
    filters: { ...group.filters, ...base },
  }));
}

/** Each record in the first section that found it; a section left empty is dropped. */
export function sectionOptions(
  sections: LinkSection[],
  answers: LinkOption[][]
): LinkSectionOptions[] {
  const shown = new Set<string>();
  return sections
    .map((section, index) => ({
      key: index,
      group: section.label,
      options: (answers[index] ?? []).filter((option) => {
        if (shown.has(option.value)) return false;
        shown.add(option.value);
        return true;
      }),
    }))
    .filter((section) => section.options.length);
}

// An empty array or no filters merge as `{}`; a filled array or a string cannot be merged.
function plainFilters(filters: unknown): Record<string, unknown> | null {
  if (filters == null) return {};
  if (Array.isArray(filters)) return filters.length ? null : {};
  if (typeof filters !== "object" || Object.getPrototypeOf(filters) !== Object.prototype) {
    return null;
  }
  return filters as Record<string, unknown>;
}
