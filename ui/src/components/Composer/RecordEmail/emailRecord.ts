import { computed, ref } from "vue";
import { call } from "frappe-ui";
import {
  useDoctypeMeta,
  type DoctypeMeta,
} from "../../../composables/useDoctypeMeta";

/** The record the writer is on: its doc for the subject and templates, and its title for the header. */
export function useEmailRecord(doctype: string, name: string) {
  const { meta, error } = useDoctypeMeta(doctype);
  const doc = ref<Record<string, any> | null>(null);
  call<Record<string, any>>("frappe.client.get", { doctype, name })
    .then((loaded) => (doc.value = loaded))
    .catch(() => (doc.value = { doctype, name }));

  const title = computed(() => titleOf(meta.value, doc.value ?? {}, name));
  const ready = computed(
    () => doc.value !== null && (meta.value !== null || error.value !== null)
  );

  /** Desk v1's subject: the subject field, else the title field, else the name. */
  function defaultSubject() {
    const field = meta.value?.subject_field;
    return (field && doc.value?.[field]) || title.value;
  }

  return { doc, title, ready, defaultSubject };
}

function titleOf(
  meta: DoctypeMeta | null,
  doc: Record<string, any>,
  name: string
): string {
  const field = meta?.title_field;
  return String((field && doc[field]) || name);
}
