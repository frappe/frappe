import type { ListColumn } from "./types";

export const CHECKBOX_TRACK = "2rem";
const LEADING_AUTO_TRACK = "minmax(0, 2fr)";
const AUTO_TRACK = "minmax(0, 1fr)";
export const SUFFIX_TRACK = "2.75rem";

/**
 * The grid tracks: the checkbox column, then one per shown column, with a draft width winning.
 * A `suffix` lane follows the last column; a filler track takes the space left after it.
 */
export function columnTracks(
  columns: ListColumn[],
  drafts: Record<string, string> = {},
  options: { suffix?: boolean } = {}
): string[] {
  const tracks = columns.map((column, index) =>
    trackFor(column, drafts[column.fieldname], index)
  );
  const flexible = tracks.some((track) => track.includes("fr"));
  if (options.suffix) tracks.push(SUFFIX_TRACK);
  if (!flexible) tracks.push(AUTO_TRACK);
  return [CHECKBOX_TRACK, ...tracks];
}

function trackFor(
  column: ListColumn,
  draft: string | undefined,
  index: number
): string {
  const width = draft ?? column.width;
  if (width) return width;
  return index === 0 ? LEADING_AUTO_TRACK : AUTO_TRACK;
}
