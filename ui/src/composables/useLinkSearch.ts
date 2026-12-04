// The options behind a link picker: the server's matches for the typed text; the last answer wins.
import { computed, ref, shallowRef, toValue } from "vue";
import type { ComputedRef, MaybeRefOrGetter } from "vue";
import { searchLinks } from "../components/Link/searchLinks";
import { toLinkOption } from "../components/Link/linkOption";

export interface LinkSearchOption {
  label: string;
  value: string;
  description?: string;
}

export interface UseLinkSearch {
  /** `null` until the first answer, so a host can tell "nothing found" from "not asked yet". */
  data: ComputedRef<LinkSearchOption[] | null>;
  loading: ComputedRef<boolean>;
  error: ComputedRef<unknown>;
  /** `fresh` asks past any cached answer, as after a record is created; a posted search is never cached. */
  search: (txt?: string, options?: { fresh?: boolean }) => Promise<void>;
}

export function useLinkSearch(
  doctype: MaybeRefOrGetter<string | undefined>,
  filters: MaybeRefOrGetter<unknown> = {},
  limit?: number
): UseLinkSearch {
  // Rows with the doctype and filters they answer, so a changed target never shows stale rows.
  const answer = shallowRef<{ key: string; rows: LinkSearchOption[] } | null>(null);
  const currentKey = () => JSON.stringify([toValue(doctype) ?? "", toValue(filters) ?? null]);
  const loading = ref(false);
  const error = ref<unknown>(null);
  let generation = 0;

  async function search(txt = ""): Promise<void> {
    const target = toValue(doctype);
    if (!target) return;
    const mine = ++generation;
    const key = currentKey();
    loading.value = true;
    try {
      const found = await searchLinks(target, { txt, filters: toValue(filters), limit });
      if (mine !== generation) return;
      answer.value = { key, rows: (found ?? []).map(toLinkOption) };
      error.value = null;
    } catch (failure) {
      if (mine === generation) error.value = failure;
    } finally {
      if (mine === generation) loading.value = false;
    }
  }

  return {
    data: computed(() => (answer.value?.key === currentKey() ? answer.value.rows : null)),
    loading: computed(() => loading.value),
    error: computed(() => error.value),
    search,
  };
}
