import type { Filters } from "@/runtime/types/Studio/StudioResource"

export type DataSourceVersion = "v1" | "v2"

// A saved data source, ready to run: its JSON is parsed, its scripts are functions, and its
// filters and params are getters that evaluate the {{ }} values.
export type DataSourceOptions = ListOptions | DocumentOptions | APIOptions

type CommonOptions = {
	auto: boolean
	transform?: (data: any) => any
	onSuccess?: (data: any) => unknown
	onError?: (error: any) => unknown
}

export type ListOptions = CommonOptions & {
	type: "Document List"
	doctype: string
	fields: string[]
	filters: () => Partial<Filters> | undefined
	orderBy?: string
	limit?: number
}

export type DocumentOptions = CommonOptions & {
	type: "Document"
	doctype: string
	name?: string
	// set when the document is found by filters instead of by name
	filters?: () => Partial<Filters> | undefined
	methods: Record<string, string>
}

export type APIOptions = CommonOptions & {
	type: "API Resource"
	url: string
	method: "GET" | "POST" | "PUT" | "DELETE"
	params: () => Record<string, any> | undefined
}
