import { computed, effectScope, getCurrentScope, watch, type EffectScope } from "vue"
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
	handleSuccess: (script: string, data: DataResult) => unknown
	handleError: (script: string, error: unknown) => unknown
}

// v1.ts and v2.ts each export one set, for the app's "Data Source Version".
export type DataSourceBuilders = {
	getListResource: (resource: DocumentListResource, helpers: DataSourceHelpers) => Record<string, any>
	getAPIResource: (resource: APIResource, helpers: DataSourceHelpers) => Record<string, any>
	getDocumentResource: (resource: DocumentResource, helpers: DataSourceHelpers, name?: string) => Record<string, any>
	findDocumentName: (doctype: string, filters: Partial<Filters>) => Promise<string | undefined>
}

// Call it inside the page's effect scope, which owns the watchers.
export async function addDataSource(
	resource: Resource,
	pageResources: Record<string, any>,
	builders: DataSourceBuilders,
	helpers: DataSourceHelpers,
) {
	switch (resource.resource_type) {
		case "Document":
			return addDocumentResource(resource, pageResources, builders, helpers)
		case "Document List":
			pageResources[resource.resource_name] = builders.getListResource(resource, helpers)
			break
		case "API Resource":
			pageResources[resource.resource_name] = builders.getAPIResource(resource, helpers)
			break
	}
}

async function addDocumentResource(
	resource: DocumentResource,
	pageResources: Record<string, any>,
	builders: DataSourceBuilders,
	helpers: DataSourceHelpers,
) {
	if (!resource.fetch_document_using_filters || !resource.filters) {
		pageResources[resource.resource_name] = builders.getDocumentResource(resource, helpers, resource.document_name)
		return
	}

	// A filter change means a new docname, so the entry is replaced with a resource for that document.
	// loadDoc is the entry's only writer; latestRequest keeps only the newest lookup's result.
	const pageScope = getCurrentScope()!
	let latestRequest = 0
	let docScope: EffectScope | undefined
	async function loadDoc(currentFilters: Partial<Filters>) {
		const request = ++latestRequest
		const docname = await resolveDocumentName(resource, currentFilters, builders)
		// A lookup can end after the page closed. Its document does not belong to the next page.
		if (request !== latestRequest || !pageScope.active) return
		// The replaced document has watchers, and they keep it in memory until the page closes.
		docScope?.stop()
		if (!docname) {
			pageResources[resource.resource_name] = undefined
			return
		}
		docScope = pageScope.run(() => effectScope())!
		const doc = docScope.run(() => builders.getDocumentResource(resource, helpers, docname))!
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

async function resolveDocumentName(
	resource: DocumentResource,
	filters: Partial<Filters>,
	builders: DataSourceBuilders,
) {
	// the common `name = {{ route.params.id }}` case resolves to the docname itself — no server lookup needed
	const keys = Object.keys(filters)
	if (keys.length === 1 && keys[0] === "name") {
		const name = filters.name as unknown
		if (typeof name === "string") return name
		if (Array.isArray(name) && name[0] === "=") return name[1]
	}
	// other filters (e.g. category = tech) need a lookup for one matching doc's name
	return builders.findDocumentName(resource.document_type, filters)
}

export function getFields(resource: DocumentListResource): string[] {
	return typeof resource.fields === "string" ? JSON.parse(resource.fields) : []
}
