import { computed, getCurrentScope, toRaw, watch } from "vue"
import { useCall, useDoc, useList } from "frappe-ui"
import type { APIOptions, DocumentOptions, ListOptions } from "@/runtime/pages/dataSources/types"
import type { Filters } from "@/runtime/types/Studio/StudioResource"

// Data sources of an app that has "Data Source Version" set to v2. They call API v2.
// Without Auto fetch, a source loads only when a script asks, so `auto` also sets `refetch`.

export function createListSource(options: ListOptions) {
	return useList({
		doctype: options.doctype,
		fields: options.fields.length ? options.fields : ["*"],
		filters: () => options.filters() || {},
		orderBy: options.orderBy,
		limit: options.limit,
		// bindings read `data` before the first response
		initialData: [],
		immediate: options.auto,
		refetch: options.auto,
		transform: skipAfterClose(options.transform),
		onSuccess: skipAfterClose(options.onSuccess),
		onError: skipAfterClose(options.onError),
	})
}

export function createAPISource(options: APIOptions) {
	// Evaluation returns a new object each time. A request with a body is sent again when
	// its params object changes, so keep the same object until a value changes.
	const params = computed<Record<string, any> | undefined>((previous) => {
		const evaluated = options.params()
		return JSON.stringify(evaluated) === JSON.stringify(previous) ? previous : evaluated
	})
	const call = useCall({
		url: getAPIv2URL(options.url),
		method: options.method,
		params: () => params.value,
		immediate: options.auto,
		refetch: options.auto,
		transform: skipAfterClose(options.transform),
		onSuccess: skipAfterClose(options.onSuccess),
		onError: skipAfterClose(options.onError),
	})
	// Params sent with submit(params) stay in use until reset, and would hide a changed binding.
	watch(params, () => call.reset())
	return call
}

// The data layer reads `data` from the response, and only API v2 sends it.
function getAPIv2URL(url: string) {
	if (url.startsWith("/api/method/")) return url.replace("/api/method/", "/api/v2/method/")
	return url.startsWith("/") || /^https?:\/\//i.test(url) ? url : `/api/v2/method/${url}`
}

export function createDocumentSource(options: DocumentOptions, name?: string) {
	const transform = skipAfterClose(options.transform)
	const document = useDoc({
		doctype: options.doctype,
		// a filter can give the name as a number, and useDoc accepts only a string
		name: String(name ?? ""),
		immediate: options.auto,
		methods: options.methods,
		// useDoc transforms the stored document on every read, so a transform that edits it in place
		// needs a copy. A transform that returns nothing keeps its edits, as on v1.
		transform:
			transform &&
			((doc: any) => {
				const copy = structuredClone(toRaw(doc))
				return transform(copy) ?? copy
			}),
	})
	const onSuccess = skipAfterClose(options.onSuccess)
	if (onSuccess) document.onSuccess(onSuccess)
	const { onError } = options
	if (onError) {
		watch(
			() => document.error,
			(error: unknown) => error && onError(error),
		)
	}
	return document
}

// Data can change after its page closed or its document was replaced. Its scripts must not run then.
// A skipped transform returns undefined, which leaves the data as it is.
function skipAfterClose(script?: (value: any) => any) {
	const scope = getCurrentScope()!
	return script && ((value: any) => (scope.active ? script(value) : undefined))
}

export async function findDocumentName(doctype: string, filters: Partial<Filters>) {
	const matches = useCall({
		url: `/api/v2/document/${doctype}`,
		params: { fields: ["name"], filters, limit: 1 },
		immediate: false,
	})
	// submit() rejects when the lookup fails; execute() would look like no match
	const rows = (await matches.submit()) as { name: string }[] | null
	return rows?.[0]?.name
}
