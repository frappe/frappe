import { computed, watch } from "vue"
import { call, createDocumentResource, createListResource, createResource } from "frappe-ui"
import { getFields, type DataSourceHelpers } from "@/runtime/pages/dataSources"
import type { Filters, DocumentResource, DocumentListResource, APIResource } from "@/runtime/types/Studio/StudioResource"

// Data sources of an app that has "Data Source Version" set to v1. These resources call the
// frappe.client methods, which Frappe removes in version 18. Remove this file with that option.

export function getListResource(resource: DocumentListResource, helpers: DataSourceHelpers) {
	const fields = getFields(resource)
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

export function getAPIResource(resource: APIResource, helpers: DataSourceHelpers) {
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

// Evaluate a resource's dynamic input ({{ }} filters/params) and return the initial value,
// then call onChange whenever a route/variable change alters the result
function useDynamicParams<T>(evaluate: () => T, onChange: (value: T) => void): T {
	const evaluated = computed(evaluate)
	watch(
		() => JSON.stringify(evaluated.value),
		() => onChange(evaluated.value),
	)
	return evaluated.value
}

export function getDocumentResource(resource: DocumentResource, helpers: DataSourceHelpers, name?: string) {
	return createDocumentResource({
		doctype: resource.document_type,
		name,
		auto: resource.auto,
		whitelistedMethods: helpers.getWhitelistedMethods(resource),
		...helpers.getTransforms(resource),
		...helpers.getSuccessErrorHandlers(resource),
	})
}

export async function findDocumentName(doctype: string, filters: Partial<Filters>): Promise<string | undefined> {
	const doc = await call("frappe.client.get_value", { doctype, fieldname: "name", filters })
	return doc?.name
}
