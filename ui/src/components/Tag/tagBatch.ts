import type { AddedTag } from "./types";

/** Split a `_user_tags` value into unique, trimmed names. */
export function parseTags(value?: string | null): string[] {
  return [
    ...new Set(
      (value || "")
        .split(",")
        .map((tag) => tag.trim())
        .filter(Boolean),
    ),
  ];
}

/** The one batch a picker session sends: tags added and removed since `base`. */
export function diffTags(
  base: string[],
  next: string[],
  colors: Record<string, string> = {},
): { added: AddedTag[]; removed: string[] } {
  const added: AddedTag[] = next
    .filter((name) => !base.includes(name))
    .map((name) => (colors[name] ? { name, color: colors[name] } : { name }));
  const removed = base.filter((name) => !next.includes(name));
  return { added, removed };
}
