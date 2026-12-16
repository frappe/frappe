// The title a Link value shows before its options load, for a caller that passes none.
import { computed, reactive, toValue, watch } from "vue";
import type { ComputedRef, MaybeRefOrGetter } from "vue";
import { readLinkTitle } from "./readLinkTitle";

// One read per `Doctype::name` for the page; a value with no title of its own is kept as its name.
const titles = reactive<Record<string, string>>({});
const asked = new Set<string>();
// Titles the app gave: they win over a read that was still on its way.
const seeded = new Set<string>();

/** The value's title when its doctype shows titles in links; undefined until read, when off, or when it has none. */
export function useLinkTitle(
  doctype: MaybeRefOrGetter<string | undefined>,
  name: MaybeRefOrGetter<string | null | undefined>,
  enabled: MaybeRefOrGetter<boolean>
): ComputedRef<string | undefined> {
<<<<<<< HEAD
  const keyOf = () => {
    const target = toValue(doctype);
    const value = toValue(name);
    return toValue(enabled) && target && value ? `${target}::${value}` : undefined;
  };
  watch(keyOf, (key) => key && read(key, toValue(doctype)!, String(toValue(name))), { immediate: true });
  return computed(() => {
    const key = keyOf();
    const title = key ? titles[key] : undefined;
    return title && title !== toValue(name) ? title : undefined;
  });
}

function read(key: string, doctype: string, name: string) {
=======
  const record = () => {
    const target = toValue(doctype);
    const value = toValue(name);
    return toValue(enabled) && target && value ? { doctype: target, name: String(value) } : null;
  };
  // Reads as soon as the value is known, not when the title is first shown.
  watch(record, (value) => value && getLinkTitle(value.doctype, value.name), { immediate: true });
  return computed(() => {
    const value = record();
    return value ? getLinkTitle(value.doctype, value.name) : undefined;
  });
}

/** `useLinkTitle` for several values of one doctype: each value with a title of its own, mapped to it. */
export function useLinkTitles(
  doctype: MaybeRefOrGetter<string | undefined>,
  names: MaybeRefOrGetter<string[]>,
  enabled: MaybeRefOrGetter<boolean>
): ComputedRef<Map<string, string>> {
  const target = () => (toValue(enabled) ? toValue(doctype) : undefined);
  const wanted = () => (target() ? toValue(names).filter(Boolean) : []);
  watch(wanted, (values) => values.forEach((value) => read(target()!, value)), { immediate: true });
  return computed(() => {
    const found = new Map<string, string>();
    for (const value of wanted()) {
      const title = titles[keyOf(target()!, value)];
      if (title && title !== value) found.set(value, title);
    }
    return found;
  });
}

/**
 * The record's title from the page's cache, read once on a miss. Reactive: undefined while
 * it loads, when the read fails, and when the record has no title of its own.
 */
export function getLinkTitle(doctype: string, name: string): string | undefined {
  read(doctype, name);
  const title = titles[keyOf(doctype, name)];
  return title && title !== name ? title : undefined;
}

/**
 * Titles the page already holds, as `{ name: title }`, so no Link asks for them.
 * An empty title, or the name itself, means the record has none.
 */
export function setLinkTitles(doctype: string, known: Record<string, string>): void {
  for (const [name, title] of Object.entries(known)) {
    const key = keyOf(doctype, name);
    asked.add(key);
    seeded.add(key);
    titles[key] = title || name;
  }
}

const keyOf = (doctype: string, name: string) => `${doctype}::${name}`;

function read(doctype: string, name: string) {
  const key = keyOf(doctype, name);
>>>>>>> b180670 (feat(ui): let apps seed and read the Link title cache)
  if (asked.has(key)) return;
  asked.add(key);
  // A failed read is not asked again on this page, so a missing permission cannot repeat its message.
  readLinkTitle(doctype, name)
    .then((title) => {
      if (!seeded.has(key)) titles[key] = typeof title === "string" && title ? title : name;
    })
    .catch(() => {});
}

/** Drops every read and set title, so one test's answer cannot reach the next. */
export function resetLinkTitles(): void {
  for (const key of Object.keys(titles)) delete titles[key];
  asked.clear();
  seeded.clear();
}
