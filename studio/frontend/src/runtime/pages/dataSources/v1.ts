import { computed, watch } from "vue"
import { call, createDocumentResource, createListResource, createResource } from "frappe-ui"
import type { APIOptions, DocumentOptions, ListOptions } from "@/runtime/pages/dataSources/types"
import type { Filters } from "@/runtime/types/Studio/StudioResource"

// Data sources of an app that has "Data Source Version" set to v1. These resources call the
// frappe.client methods, which Frappe removes in version 18. Remove this file with that option.

export function createListSource(options: ListOptions) {
	const list = createListResource({
		doctype: options.doctype,
		fields: options.fields.length ? options.fields : "*",
		filters: useDynamicParams(options.filters, (filters) => {
			list.update({ filters })
			if (list.auto) list.reload()
		}),
		orderBy: options.orderBy,
		pageLength: options.limit,
		auto: options.auto,
		transform: options.transform,
		onSuccess: options.onSuccess,
		onError: options.onError,
	})
	// bindings read `data` before the first response, and frappe-ui starts it as null
	list.data = []
	return list
}

export function createAPISource(options: APIOptions) {
	const resource = createResource({
		url: options.url,
		method: options.method,
		params: useDynamicParams(options.params, (params) => {
			resource.update({ params })
			if (resource.auto) resource.reload()
		}),
		auto: options.auto,
		transform: options.transform,
		onSuccess: options.onSuccess,
		onError: options.onError,
	})
	return resource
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

export function createDocumentSource(options: DocumentOptions, name?: string) {
	return createDocumentResource({
		doctype: options.doctype,
		name,
		auto: options.auto,
		whitelistedMethods: options.methods,
		transform: options.transform,
		onSuccess: options.onSuccess,
		onError: options.onError,
	})
}

export async function findDocumentName(
	doctype: string,
	filters: Partial<Filters>,
): Promise<string | undefined> {
	const doc = await call("frappe.client.get_value", { doctype, fieldname: "name", filters })
	return doc?.name
}
