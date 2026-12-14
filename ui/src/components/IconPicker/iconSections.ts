import { COMMON_ICONS } from "./iconSource";

/** A search shows this many icons at most; a longer search narrows the rest. */
export const SHOWN_LIMIT = 96;
/** The grid's columns; arrow keys move by these rows. */
export const COLUMNS = 8;

export interface IconSection {
  /** "Custom" or "Lucide"; absent when the site has no Custom Icons, as desk shows them. */
  label?: string;
  icons: string[];
}

export interface IconSets {
  lucide: string[];
  custom: string[];
}

export interface IconMatches {
  sections: IconSection[];
  /** How many matches the limit left out. */
  hidden: number;
}

/** The grid for a search: Custom first, then Lucide. With no search, every Custom Icon and the common Lucide set. */
export function iconSections(query: string, sets: IconSets): IconMatches {
  const needle = searchNeedle(query);
  const custom = needle ? rank(sets.custom, needle) : sets.custom;
  // a Custom Icon wins its name, so the common set leaves it out, as sets.lucide does
  const customNames = new Set(sets.custom);
  const common = COMMON_ICONS.filter((name) => !customNames.has(name));
  const lucide = needle
    ? rank(sets.lucide.length ? sets.lucide : common, needle)
    : common;
  const shownCustom = custom.slice(0, SHOWN_LIMIT);
  const shownLucide = lucide.slice(0, SHOWN_LIMIT - shownCustom.length);
  const hidden =
    custom.length + lucide.length - shownCustom.length - shownLucide.length;
  if (!sets.custom.length)
    return { sections: section(undefined, shownLucide), hidden };
  return {
    sections: [
      ...section("Custom", shownCustom),
      ...section("Lucide", shownLucide),
    ],
    hidden,
  };
}

/** The grid's rows, across sections: a section starts a new row. */
export function iconRows(sections: IconSection[]): string[][] {
  return sections.flatMap((section) =>
    Array.from(
      { length: Math.ceil(section.icons.length / COLUMNS) },
      (_, row) => section.icons.slice(row * COLUMNS, (row + 1) * COLUMNS)
    )
  );
}

/** How a name reads to people: `share-2` as "share 2". */
export function iconLabel(name: string): string {
  return name.replaceAll("-", " ").replaceAll("_", " ");
}

// Names are kebab-case: "map pin" finds `map-pin`.
function searchNeedle(query: string): string {
  return query.trim().toLowerCase().replace(/\s+/g, "-");
}

// The exact name leads, then names that start with the search.
function rank(names: string[], needle: string): string[] {
  const matches = names.filter((name) => name.toLowerCase().includes(needle));
  const score = (name: string) =>
    name.toLowerCase() === needle
      ? 0
      : name.toLowerCase().startsWith(needle)
      ? 1
      : 2;
  return matches.sort((a, b) => score(a) - score(b));
}

function section(label: string | undefined, icons: string[]): IconSection[] {
  return icons.length ? [{ label, icons }] : [];
}
