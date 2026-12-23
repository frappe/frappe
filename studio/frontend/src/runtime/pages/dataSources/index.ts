import { computed, effectScope, getCurrentScope, shallowRef, watch, type EffectScope } from "vue"
import * as v1 from "@/runtime/pages/dataSources/v1"
import * as v2 from "@/runtime/pages/dataSources/v2"
import type { DataSourceOptions, DataSourceVersion, DocumentOptions } from "@/runtime/pages/dataSources/types"
import type { Filters } from "@/runtime/types/Studio/StudioResource"

// Call it inside the page's effect scope, which owns the watchers.
// An app without a version was saved before versions existed, so it runs on v1.
export async function createDataSource(options: DataSourceOptions, version?: DataSourceVersion) {
	const { createListSource, createAPISource, createDocumentSource } = version === "v2" ? v2 : v1
	switch (options.type) {
		case "Document List":
			return createListSource(options)
		case "API Resource":
			return createAPISource(options)
		case "Document":
			if (options.filters) return createFilteredDocumentSource(options, options.filters, version)
			return createDocumentSource(options, options.name)
	}
}

// A filter change means a new docname, so the ref gets a new document source.
async function createFilteredDocumentSource(
	options: DocumentOptions,
	getFilters: NonNullable<DocumentOptions["filters"]>,
	version?: DataSourceVersion,
) {
	const { createDocumentSource, findDocumentName } = version === "v2" ? v2 : v1
	const source = shallowRef<Record<string, any>>()

	// Each lookup owns a scope. A newer lookup or the closed page stops it, and then its result is dropped.
	const pageScope = getCurrentScope()!
	let documentScope: EffectScope | undefined
	async function loadDocument(filters: Partial<Filters>) {
		documentScope?.stop()
		const scope = pageScope.run(() => effectScope())!
		documentScope = scope
		const name = await scope.run(() => resolveDocumentName(options.doctype, filters, findDocumentName))
		if (!scope.active) return
		source.value = name ? scope.run(() => createDocumentSource(options, name)) : undefined
	}

	const filters = computed(() => getFilters() || {})
	watch(
		() => JSON.stringify(filters.value),
		() => loadDocument(filters.value),
	)
	await loadDocument(filters.value)
	return source
}

async function resolveDocumentName(
	doctype: string,
	filters: Partial<Filters>,
	findDocumentName: (doctype: string, filters: Partial<Filters>) => Promise<string | undefined>,
) {
	// A lookup leaves out an empty filter, so it could find a document that the page did not ask for.
	if (Object.values(filters).includes(undefined)) return

	// the common `name = {{ route.params.id }}` case resolves to the docname itself — no server lookup needed
	const keys = Object.keys(filters)
	if (keys.length === 1 && keys[0] === "name") {
		const name = filters.name as unknown
		if (typeof name === "string") return name
		if (Array.isArray(name) && name[0] === "=") return name[1]
	}
	// other filters (e.g. category = tech) need a lookup for one matching doc's name
	return findDocumentName(doctype, filters)
}
