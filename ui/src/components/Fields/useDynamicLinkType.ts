// The doctype a Dynamic Link picks from, named by its sibling field, and what to tell a reader while there is none.
import { computed, inject, toValue } from "vue";
import type { ComputedRef, MaybeRefOrGetter } from "vue";
import { DocKey, FieldLabelKey, ParentDocKey } from "./types";
import type { FieldMeta } from "./types";
import { pickSiblingValue } from "../FormLayout/pickSiblingValue";
import { translate as __ } from "../../utils/translate";

export interface UseDynamicLinkType {
  /** The doctype the sibling field holds; empty while it is unset, and for any other fieldtype. */
  doctype: ComputedRef<string>;
  /** Why nothing can be picked yet, such as "Set Reference Type first"; empty once the type is set. */
  missingType: ComputedRef<string>;
}

export function useDynamicLinkType(
  field: MaybeRefOrGetter<FieldMeta>,
  row?: MaybeRefOrGetter<Record<string, any> | undefined>
): UseDynamicLinkType {
  const doc = inject(DocKey, null);
  const parentDoc = inject(ParentDocKey, null);
  const labelOf = inject(FieldLabelKey, null);

  const isDynamicLink = computed(() => toValue(field).fieldtype === "Dynamic Link");

  const doctype = computed(() => {
    const sibling = toValue(field).options;
    if (!isDynamicLink.value || !sibling) return "";
    const records = { row: toValue(row), doc: doc?.value, parentDoc: parentDoc?.value };
    const value = pickSiblingValue(records, sibling);
    return typeof value === "string" ? value : "";
  });

  const missingType = computed(() => {
    if (!isDynamicLink.value || doctype.value) return "";
    const label = labelOf?.(toValue(field).options ?? "");
    return label ? __("Set {0} first", [__(label)]) : __("Set the type first");
  });

  return { doctype, missingType };
}
