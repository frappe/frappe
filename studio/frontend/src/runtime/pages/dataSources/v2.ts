import { computed, watch } from "vue"
import { useCall, useDoc, useList } from "frappe-ui"
import type {
	Filters,
	Resource,
	DocumentResource,
	DocumentListResource,
	APIResource,
	DataResult,
} from "@/runtime/types/Studio/StudioResource"

export type DataSourceHelpers = {
	getEvaluatedFilters: (filters?: Filters | null) => Partial<Filters> | undefined
	getAPIParams: (params?: Record<string, any> | string | null) => Record<string, any> | null
	getTransforms: (resource: Resource) => Record<string, any>
	getSuccessErrorHandlers: (resource: Resource) => Record<string, any>
	getWhitelistedMethods: (resource: DocumentResource) => Record<string, string>
	resolveDocnameFromFilters: (resource: DocumentResource, filters: Partial<Filters>) => Promise<string | undefined>
	handleSuccess: (script: string, data: DataResult) => unknown
	handleError: (script: string, error: unknown) => unknown
	runInResourceScope: <T>(createResource: () => T) => T
}

// Data sources of an app that has "Data Source Version" set to v2. They call API v2.
// Call it inside the page's effect scope, which owns the watchers.
export async function addV2PageResource(
	resource: Resource,
	pageResources: Record<string, any>,
	helpers: DataSourceHelpers,
) {
	switch (resource.resource_type) {
		case "Document":
			return addDocumentResource(resource, pageResources, helpers)
		case "Document List":
			pageResources[resource.resource_name] = getListResource(resource, helpers)
			break
		case "API Resource":
			pageResources[resource.resource_name] = getAPIResource(resource, helpers)
			break
	}
}

function getListResource(resource: DocumentListResource, helpers: DataSourceHelpers) {
	let fields = []
	if ("fields" in resource && typeof resource.fields === "string") {
		fields = JSON.parse(resource.fields)
	}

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

function getAPIResource(resource: APIResource, helpers: DataSourceHelpers) {
	// Evaluation returns a new object each time. A request with a body is sent again when
	// its params object changes, so keep the same object until a value changes.
	let lastParams: Record<string, any> | undefined
	const params = computed(() => {
		const evaluated = helpers.getAPIParams(resource.params) ?? undefined
		if (JSON.stringify(evaluated) !== JSON.stringify(lastParams)) lastParams = evaluated
		return lastParams
	})
	return useCall({
		url: getAPIv2URL(resource.url),
		method: resource.method,
		params: () => params.value,
		...getFetchTriggers(resource),
		...helpers.getTransforms(resource),
		...helpers.getSuccessErrorHandlers(resource),
	})
}

// The data layer reads `data` from the response, and only API v2 sends it.
function getAPIv2URL(url: string) {
	if (url.startsWith("/api/method/")) return url.replace("/api/method/", "/api/v2/method/")
	return url.startsWith("/") ? url : `/api/v2/method/${url}`
}

// Without Auto fetch, a resource loads only when a script asks, also after its inputs change.
function getFetchTriggers(resource: Resource) {
	return { immediate: Boolean(resource.auto), refetch: Boolean(resource.auto) }
}

async function addDocumentResource(
	resource: DocumentResource,
	pageResources: Record<string, any>,
	helpers: DataSourceHelpers,
) {
	function getDocumentResource(name?: string) {
		const doc = useDoc({
			doctype: resource.document_type,
			name: name || "",
			immediate: Boolean(resource.auto),
			methods: helpers.getWhitelistedMethods(resource),
			...helpers.getTransforms(resource),
		})
		if (resource.on_success) {
			doc.onSuccess((data: DataResult) => helpers.handleSuccess(resource.on_success!, data))
		}
		if (resource.on_error) {
			watch(
				() => doc.error,
				(error: unknown) => error && helpers.handleError(resource.on_error!, error),
			)
		}
		return doc
	}

	if (!resource.fetch_document_using_filters || !resource.filters) {
		pageResources[resource.resource_name] = getDocumentResource(resource.document_name)
		return
	}

	// A filter change means a new docname, so the entry is replaced with a resource for that document.
	// loadDoc is the entry's only writer; latestRequest keeps only the newest lookup's result.
	let latestRequest = 0
	async function loadDoc(currentFilters: Partial<Filters>) {
		const request = ++latestRequest
		const docname = await helpers.resolveDocnameFromFilters(resource, currentFilters)
		if (request !== latestRequest) return
		if (!docname) {
			pageResources[resource.resource_name] = undefined
			return
		}
		const doc: Record<string, any> = helpers.runInResourceScope(() => getDocumentResource(docname))
		// carry over the editor's config stamps (see setResourceConfig in setPageResources)
		const oldDoc = pageResources[resource.resource_name]
		if (oldDoc?.resource_id) {
			doc.resource_id = oldDoc.resource_id
			doc.resource_type = oldDoc.resource_type
		}
		pageResources[resource.resource_name] = doc
	}

	const filters = computed(() => helpers.getEvaluatedFilters(resource.filters) || {})
	watch(
		() => JSON.stringify(filters.value),
		() => loadDoc(filters.value),
	)
	await loadDoc(filters.value)
}
