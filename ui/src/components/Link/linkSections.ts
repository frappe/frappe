import type { LinkGroup, LinkOption } from "./types";

/** The rows a section shows at most. */
export const SECTION_ROWS = 10;

/**
 * One section's search: its label and its own filters within the field's; the field's win on a
 * clash. Each earlier section can take up to `SECTION_ROWS` of its rows, so it asks for that many
 * more per earlier section and still has `SECTION_ROWS` left to show.
 */
export interface LinkSection {
  label: string;
  filters: Record<string, unknown>;
  limit: number;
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
  return groups.map((group, index) => ({
    label: group.label,
    filters: { ...group.filters, ...base },
    limit: SECTION_ROWS * (index + 1),
  }));
}

/** Each record in the first section that found it, at most `SECTION_ROWS` a section; a section
 *  left empty is dropped. */
export function sectionOptions(
  sections: LinkSection[],
  answers: LinkOption[][]
): LinkSectionOptions[] {
  const shown = new Set<string>();
  const result: LinkSectionOptions[] = [];
  sections.forEach((section, index) => {
    const options = (answers[index] ?? [])
      .filter((option) => !shown.has(option.value))
      .slice(0, SECTION_ROWS);
    options.forEach((option) => shown.add(option.value));
    if (options.length) result.push({ key: index, group: section.label, options });
  });
  return result;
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
