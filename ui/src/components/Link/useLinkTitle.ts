// The title a Link value shows before its options load, for a caller that passes none.
import { computed, reactive, toValue, watch } from "vue";
import type { ComputedRef, MaybeRefOrGetter } from "vue";
import { readLinkTitle } from "./readLinkTitle";

// One read per `Doctype::name` for the page; a value with no title of its own is kept as its name.
const titles = reactive<Record<string, string>>({});
const asked = new Set<string>();

/** The value's title when its doctype shows titles in links; undefined until read, when off, or when it has none. */
export function useLinkTitle(
  doctype: MaybeRefOrGetter<string | undefined>,
  name: MaybeRefOrGetter<string | null | undefined>,
  enabled: MaybeRefOrGetter<boolean>
): ComputedRef<string | undefined> {
  const valueKey = () => {
    const target = toValue(doctype);
    const value = toValue(name);
    return toValue(enabled) && target && value ? keyOf(target, value) : undefined;
  };
  watch(valueKey, (key) => key && read(toValue(doctype)!, String(toValue(name))), { immediate: true });
  return computed(() => {
    const key = valueKey();
    const title = key ? titles[key] : undefined;
    return title && title !== toValue(name) ? title : undefined;
  });
}

/** `useLinkTitle` for several values of one doctype: each value with a title of its own, mapped to it. */
export function useLinkTitles(
  doctype: MaybeRefOrGetter<string | undefined>,
  names: MaybeRefOrGetter<string[]>,
  enabled: MaybeRefOrGetter<boolean>
): ComputedRef<Record<string, string>> {
  const target = () => (toValue(enabled) ? toValue(doctype) : undefined);
  const wanted = () => (target() ? toValue(names).filter(Boolean) : []);
  watch(wanted, (values) => values.forEach((value) => read(target()!, value)), { immediate: true });
  return computed(() => {
    const found: Record<string, string> = {};
    for (const value of wanted()) {
      const title = titles[keyOf(target()!, value)];
      if (title && title !== value) found[value] = title;
    }
    return found;
  });
}

const keyOf = (doctype: string, name: string) => `${doctype}::${name}`;

function read(doctype: string, name: string) {
  const key = keyOf(doctype, name);
  if (asked.has(key)) return;
  asked.add(key);
  // A failed read is not asked again on this page, so a missing permission cannot repeat its message.
  readLinkTitle(doctype, name)
    .then((title) => (titles[key] = typeof title === "string" && title ? title : name))
    .catch(() => {});
}

/** Drops every read title, so one test's answer cannot reach the next. */
export function resetLinkTitles(): void {
  for (const key of Object.keys(titles)) delete titles[key];
  asked.clear();
}
