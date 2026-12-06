import { computed, watch } from "vue";
import type { Ref } from "vue";
import { useLinkSearches } from "../../composables/useLinkSearch";
import { toIdOption } from "./linkOption";
import { linkSections, sectionOptions } from "./linkSections";
import { useLinkTitle } from "./useLinkTitle";
import type { LinkOption, LinkProps } from "./types";

type LinkSource = Pick<LinkProps, "doctype" | "filters" | "groups" | "title" | "idLabels">;

// A search's answer is reused this long; the same search after it asks again.
const OPTIONS_MAX_AGE_MS = 60_000;

/**
 * The options a Link shows, for its popover or its phone sheet: one search per `groups` section,
 * or one with the field's filters; labels by ID with `idLabels`; and the value's own title, which
 * leads the list until the search finds the value.
 */
export function useLinkOptions(props: LinkSource, model: Ref<string | null>, open: Ref<boolean>) {
  const sections = computed(() => linkSections(props.filters, props.groups));
  const searches = useLinkSearches(
    () => props.doctype,
    () => sections.value ?? [{ filters: props.filters }]
  );

  // The search labels by title; relabelling its options by ID matches `toIdOption` on the raw rows.
  const answers = computed(() =>
    props.idLabels ? searches.data.value?.map((rows) => rows.map(toIdOption)) : searches.data.value
  );
  const grouped = computed(() =>
    sections.value && answers.value ? sectionOptions(sections.value, answers.value) : null
  );
  const flat = computed<LinkOption[]>(
    () => grouped.value?.flatMap((section) => section.options) ?? answers.value?.[0] ?? []
  );

  // With no `title` from the caller, the value's own title is read, so it shows before the search runs.
  const readTitle = useLinkTitle(
    () => props.doctype,
    model,
    () => !props.title && !props.idLabels
  );
  const title = computed(() => props.title || readTitle.value);

  const titleOption = computed<LinkOption | null>(() => {
    const known = flat.value.some((option) => option.value === model.value);
    return title.value && model.value && !known
      ? { label: title.value, value: model.value }
      : null;
  });

  let searched: string | null = null;
  let searchedAt = 0;

  function load(text = "", fresh = false) {
    searched = text;
    searchedAt = Date.now();
    void searches.search(text, { fresh });
  }

  /** Searches `text`, unless the last answer was for it and is fresh. */
  function refresh(text = "") {
    const expired = Date.now() - searchedAt > OPTIONS_MAX_AGE_MS;
    if (searched !== text || expired || searches.error.value) load(text);
  }

  // By value: a form resolves a field's filters afresh on each render.
  watch([() => props.doctype, () => JSON.stringify([props.filters ?? {}, props.groups])], () => {
    searched = null;
    if (open.value) load("");
  });

  return { searches, grouped, flat, titleOption, load, refresh };
}
