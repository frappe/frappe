import { ref, shallowRef, watch, type Ref } from "vue";
import type { Country } from "./types";
import { defaultCountry, joinPhoneDetails, splitPhoneDetails } from "./utils";

/**
 * The country and number of a phone value, and the edits to them. The model is written only
 * on an edit: showing, focusing or leaving a value never rewrites it, whatever its format.
 * `onCommit` gets an edited value once.
 */
export function usePhoneNumber(
  model: Ref<string | null | undefined>,
  onCommit: (value: string) => void
) {
  const country = shallowRef<Country | null>(null);
  const number = ref("");

  // What the model holds, and what it held before an edit that is not committed yet.
  let current = "";
  let before: string | null = null;

  read(model.value);
  watch(model, (value) => {
    if (toText(value) !== current) read(value);
  });

  function read(value: unknown) {
    current = toText(value);
    before = null;
    split(current);
  }

  // An empty number always has a country chosen, so typing one is enough. A number without a
  // dial code has none: only its reader knows the country.
  function split(value: string) {
    const parsed = splitPhoneDetails(value);
    number.value = parsed.number;
    if (parsed.country && parsed.country.isd === country.value?.isd) return;
    country.value = parsed.country ?? (parsed.number ? null : defaultCountry());
  }

  /** The number as typed, pasted or autofilled; a dial code at its start picks the country. */
  function type(text: string) {
    if (text.trim().startsWith("+") && splitPhoneDetails(text).country) {
      split(text);
    } else {
      number.value = text;
      if (!text.trim()) country.value ??= defaultCountry();
    }
    write();
  }

  function pick(picked: Country | null) {
    if (!picked) return;
    if (picked.code !== country.value?.code) {
      country.value = picked;
      write();
    }
    commit();
  }

  function write() {
    const next = joinPhoneDetails(country.value, number.value);
    if (next === current) return;
    before ??= current;
    current = next;
    model.value = next;
  }

  function commit() {
    const from = before;
    before = null;
    if (from !== null && from !== current) onCommit(current);
  }

  return { country, number, type, pick, commit };
}

function toText(value: unknown): string {
  return value == null ? "" : String(value);
}
