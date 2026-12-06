import type { TableMultiSelectOption } from "./types";

/**
 * The search's options, led by each picked value it did not find, so a picked value always has a
 * row and a label: its title when known, else the value itself.
 */
export function pickedOptions<T extends TableMultiSelectOption>(
  found: T[],
  picked: string[],
  titles?: Record<string, string>
): (T | TableMultiSelectOption)[] {
  const present = new Set(found.map((option) => option.value));
  const pickedOnly = picked
    .filter((value) => !present.has(value))
    .map((value) => ({ label: titles?.[value] ?? value, value }));
  return [...pickedOnly, ...found];
}
