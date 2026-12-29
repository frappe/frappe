import { call } from "frappe-ui";

/**
 * The linked-record read seam: one field of one record through `frappe.client.get_value`.
 * Resolves `null` when the record has no value there. A later move to `/api/v2` changes this function only.
 */
export async function readLinkedValue(doctype: string, name: string, field: string): Promise<string | null> {
  const row = await call<Record<string, string | null> | undefined>("frappe.client.get_value", {
    doctype,
    filters: { name },
    fieldname: field,
  });
  return row?.[field] ?? null;
}
