import { call } from "frappe-ui";

/**
 * The link title seam: `frappe.desk.search.get_link_title`, which answers the record's title when its
 * doctype shows titles in links and the person may read it, else the name. A later move to `/api/v2`
 * changes this function only.
 */
export function readLinkTitle(doctype: string, name: string): Promise<string | null> {
  return call<string | null>("frappe.desk.search.get_link_title", { doctype, docname: name });
}
