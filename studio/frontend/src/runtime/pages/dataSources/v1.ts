import { watch } from "vue"
import { createDocumentResource, createListResource, createResource } from "frappe-ui"
import type {
	Filters,
	Resource,
	DocumentResource,
	DocumentListResource,
	APIResource,
} from "@/runtime/types/Studio/StudioResource"
import type { DataSourceHelpers } from "@/runtime/pages/dataSources/v2"

// Data sources of an app that has "Data Source Version" set to v1. These resources call the
// frappe.client methods, which Frappe removes in version 18. Remove this file with that option.
// Call it inside the page's effect scope, which owns the watchers.
export async function addV1PageResource(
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

	const params: any = {
		doctype: resource.document_type,
		fields: fields.length ? fields : "*",
		filters: useDynamicParams(
			() => helpers.getEvaluatedFilters(resource.filters),
			(filters) => {
				listResource.update({ filters })
				if (listResource.auto) listResource.reload()
			},
		),
		pageLength: resource.limit,
		auto: resource.auto,
		...helpers.getTransforms(resource),
		...helpers.getSuccessErrorHandlers(resource),
	}
	if (resource.sort_field) {
		params["orderBy"] = `${resource.sort_field} ${resource.sort_order}`
	}
	const listResource = createListResource(params)
	// bindings read `data` before the first response, and frappe-ui starts it as null
	listResource.data = []
	return listResource
}

function getAPIResource(resource: APIResource, helpers: DataSourceHelpers) {
	const apiResource = createResource({
		url: resource.url,
		method: resource.method,
		params: useDynamicParams(
			() => helpers.getAPIParams(resource.params),
			(params) => {
				apiResource.update({ params })
				if (apiResource.auto) apiResource.reload()
			},
		),
		auto: resource.auto,
		...helpers.getTransforms(resource),
		...helpers.getSuccessErrorHandlers(resource),
	})
	return apiResource
}

async function addDocumentResource(
	resource: DocumentResource,
	pageResources: Record<string, any>,
	helpers: DataSourceHelpers,
) {
	const params = {
		doctype: resource.document_type,
		auto: resource.auto,
		whitelistedMethods: helpers.getWhitelistedMethods(resource),
		...helpers.getTransforms(resource),
		...helpers.getSuccessErrorHandlers(resource),
	}

	if (!resource.fetch_document_using_filters || !resource.filters) {
		pageResources[resource.resource_name] = createDocumentResource({ ...params, name: resource.document_name })
		return
	}

	// The docname can't change on an existing document resource (frappe-ui caches them by
	// doctype+name), so a filter change means re-resolving the docname and replacing the entry.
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
		const doc = createDocumentResource({ ...params, name: docname })
		// carry over the editor's config stamps (see setResourceConfig in setPageResources)
		const oldDoc = pageResources[resource.resource_name]
		if (oldDoc?.resource_id) {
			doc.resource_id = oldDoc.resource_id
			doc.resource_type = oldDoc.resource_type
		}
		pageResources[resource.resource_name] = doc
	}

	const filters = useDynamicParams(() => helpers.getEvaluatedFilters(resource.filters) || {}, loadDoc)
	await loadDoc(filters)
}

// Evaluate a resource's dynamic input ({{ }} filters/params) and return the initial value,
// then call onChange whenever a route/variable change alters the result
function useDynamicParams<T>(evaluate: () => T, onChange: (value: T) => void): T {
	watch(
		() => JSON.stringify(evaluate()),
		() => onChange(evaluate()),
	)
	return evaluate()
}
