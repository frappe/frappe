import { call } from "./host";

export interface LinkOption {
	value: string;
	label: string;
}

const FILTERS: Record<string, Record<string, unknown>> = {
	User: { enabled: 1, user_type: "System User" },
	DocType: { istable: 0 },
};

// Use the same permission-aware search as Desk Link fields, across the whole doctype.
export async function searchLinks(
	doctype: string,
	query = "",
	referenceDoctype: string | null = null,
	filters: Record<string, unknown> = {},
): Promise<LinkOption[]> {
	const rows = await call<{ value: string; label?: string }[]>("frappe.desk.search.search_link", {
		doctype,
		txt: query,
		filters: { ...FILTERS[doctype], ...filters },
		reference_doctype: referenceDoctype,
		page_length: 20,
	});
	return rows.map((row) => ({
		value: row.value,
		label: row.label || row.value,
	}));
}
