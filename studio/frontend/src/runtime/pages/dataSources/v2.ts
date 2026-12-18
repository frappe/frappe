import { computed, effectScope, onScopeDispose, toRaw, watch } from "vue"
import { useCall, useDoc, useList } from "frappe-ui"
import { getFields, type DataSourceHelpers } from "@/runtime/pages/dataSources"
import type {
	Filters,
	Resource,
	DocumentResource,
	DocumentListResource,
	APIResource,
	DataResult,
} from "@/runtime/types/Studio/StudioResource"

// Data sources of an app that has "Data Source Version" set to v2. They call API v2.

export function getListResource(resource: DocumentListResource, helpers: DataSourceHelpers) {
	const fields = getFields(resource)
	return useList({
		doctype: resource.document_type,
		fields: fields.length ? fields : ["*"],
		filters: () => helpers.getEvaluatedFilters(resource.filters) || {},
		orderBy: resource.sort_field ? `${resource.sort_field} ${resource.sort_order}` : undefined,
		limit: resource.limit ?? undefined,
		// bindings read `data` before the first response
		initialData: [],
		...getFetchTriggers(resource),
		...helpers.getTransforms(resource),
		...helpers.getSuccessErrorHandlers(resource),
	})
}

export function getAPIResource(resource: APIResource, helpers: DataSourceHelpers) {
	// Evaluation returns a new object each time. A request with a body is sent again when
	// its params object changes, so keep the same object until a value changes.
	let lastParams: Record<string, any> | undefined
	const params = computed(() => {
		const evaluated = helpers.getAPIParams(resource.params) ?? undefined
		if (JSON.stringify(evaluated) !== JSON.stringify(lastParams)) lastParams = evaluated
		return lastParams
	})
	const call = useCall({
		url: getAPIv2URL(resource.url),
		method: resource.method,
		params: () => params.value,
		...getFetchTriggers(resource),
		...helpers.getTransforms(resource),
		...helpers.getSuccessErrorHandlers(resource),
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

// Without Auto fetch, a resource loads only when a script asks, also after its inputs change.
function getFetchTriggers(resource: Resource) {
	return { immediate: Boolean(resource.auto), refetch: Boolean(resource.auto) }
}

export function getDocumentResource(resource: DocumentResource, helpers: DataSourceHelpers, name?: string) {
	const doc = useDoc({
		doctype: resource.document_type,
		// a filter can give the name as a number, and useDoc accepts only a string
		name: String(name ?? ""),
		immediate: Boolean(resource.auto),
		methods: helpers.getWhitelistedMethods(resource),
		transform: getDocumentTransform(resource, helpers),
	})
	if (resource.on_success) {
		// A request that is pending when the document is replaced still ends, and must not run the script.
		onScopeDispose(doc.onSuccess((data: DataResult) => helpers.handleSuccess(resource.on_success!, data)))
	}
	if (resource.on_error) {
		watch(
			() => doc.error,
			(error: unknown) => error && helpers.handleError(resource.on_error!, error),
		)
	}
	return doc
}

// useDoc transforms the stored document on every read, so a transform that edits it in place
// needs a copy. A transform that returns nothing keeps its edits, as on v1.
function getDocumentTransform(resource: DocumentResource, helpers: DataSourceHelpers) {
	const { transform } = helpers.getTransforms(resource)
	if (!transform) return
	return (doc: any) => {
		const copy = structuredClone(toRaw(doc))
		return transform(copy) ?? copy
	}
}

export async function findDocumentName(doctype: string, filters: Partial<Filters>) {
	const scope = effectScope(true)
	try {
		const matches = scope.run(() =>
			useCall({
				url: `/api/v2/document/${doctype}`,
				params: { fields: ["name"], filters, limit: 1 },
				immediate: false,
			}),
		)!
		// submit() rejects when the lookup fails; execute() would look like no match
		const rows = (await matches.submit()) as { name: string }[] | null
		return rows?.[0]?.name
	} finally {
		scope.stop()
	}
}
