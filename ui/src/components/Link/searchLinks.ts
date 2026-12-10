import { call } from "frappe-ui";

/** One `search_link` row: the record's name, its title when the doctype shows titles, and the matched fields. */
export interface LinkSearchRow {
  value: string;
  label?: string;
  description?: string;
}

export interface LinkSearchQuery {
  txt: string;
  filters?: unknown;
  /** Rows per answer; the server's default (10) when absent. */
  limit?: number;
  /** A whitelisted link query to search with instead of the doctype's own search. */
  query?: string;
}

/**
 * The Link search seam: `frappe.desk.search.search_link`, posted as develop's Link always did.
 * A later move to `/api/v2/doctype/<doctype>/search` changes this function only.
 */
export function searchLinks(doctype: string, query: LinkSearchQuery): Promise<LinkSearchRow[]> {
  const params: Record<string, unknown> = { doctype, txt: query.txt, filters: query.filters };
  if (query.limit) params.page_length = query.limit;
  if (query.query) params.query = query.query;
  return call<LinkSearchRow[]>("frappe.desk.search.search_link", params);
}
