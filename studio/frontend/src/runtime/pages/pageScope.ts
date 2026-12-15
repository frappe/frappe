import {
	ref, computed, watch, reactive, toRefs, unref, isRef, shallowRef, effectScope,
	type ComputedRef, h,
} from "vue"
import { useCall, useDoc, useList } from "frappe-ui"
import { addLegacyPageResource } from "@/runtime/pages/legacyResources"
import { studioPageResources } from "@/runtime/data/studioResources"
import { studioVariables } from "@/runtime/data/studioVariables"
import { hasBuiltPageScript, loadBuiltPageScript } from "@/runtime/data/studioPageScripts"
import { compilePageScript } from "@/runtime/browserRuntime/appRuntime"
import * as globalUtils from "@/runtime/utils/globalUtils"
import type { Socket } from "socket.io-client"
import { getInitialVariableValue, setValueInObject } from "@/runtime/utils/helpers"
import { isDynamicValue, normalizeDynamicValue } from "@/runtime/utils/code"
import { DYNAMIC_EXPRESSION_CONTENT_REGEX } from "@/runtime/utils/constants"
import { getPathParts, isFunctionExpression, toOptionalChaining } from "@/runtime/utils/parseCode"
import type {
	Filters,
	Resource,
	DocumentResource,
	DocumentListResource,
	APIResource,
	DataResult,
} from "@/runtime/types/Studio/StudioResource"
import type { StudioPage } from "@/runtime/types/Studio/StudioPage"
import type { Variable } from "@/runtime/types/Studio/StudioPageVariable"
import type { ExpressionEvaluationContext } from "@/runtime/types"
import type { Ref } from "vue"
import type { Router, RouteLocationNormalized } from "vue-router"

// One page's data: resources, variables, page script and the contexts bindings evaluate against
export function createPageScope(
	routeObject: Ref<ComputedRef | RouteLocationNormalized | undefined>,
	routerObject: Ref<Router | Readonly<Router> | undefined>,
	usesDataSourceV2: () => boolean = () => true,
	registeredComponents: Record<string, any> = {},
	socket: Socket | null = null,
	boot?: Record<string, unknown>,
) {
	const resources = ref<Record<string, Resource>>({})
	const variables = ref<Record<string, any>>({})

	// shallowRef (not ref): a deep ref would wrap this in reactive() and auto-unwrap the nested refs
	const pageScriptBindings = shallowRef<Record<string, any>>({})
	const pageScriptTemplateBindings = computed(() => {
		const unwrapped: Record<string, any> = {}
		for (const key in pageScriptBindings.value) {
			unwrapped[key] = unref(pageScriptBindings.value[key])
		}
		return unwrapped
	})
	const pageScriptError = ref<string | null>(null)
	const currentPageName = ref<string | null>(null)
	const pageSetup = shallowRef<Function | null>(null)
	const pageScriptVersion = ref(0)
	const pageScriptReady = ref(false)
	// Owns the watchers of the page's resources, so leaving the page stops them.
	let resourceScope = effectScope(true)

	// RESOURCES
	let pendingResources: Record<string, any> | null = null
	async function setPageResources(
		page: StudioPage,
		setResourceConfig: boolean = false,
		preloadedResources?: Resource[],
	) {
		stopResourceEffects()
		// Each load uses its own map, so old async updates cannot change the current page resources.
		const pageResources = reactive({}) as Record<string, any>
		pendingResources = pageResources

		let resourceRows = preloadedResources
		if (!resourceRows) {
			studioPageResources.filters = { parent: page.name }
			await studioPageResources.reload()
			if (pendingResources !== pageResources) return
			resourceRows = studioPageResources.data as Resource[]
		}

		await Promise.all(
			resourceRows.map(async (resource: Resource) => {
				await addPageResource(resource, pageResources)
				const newResource = pageResources[resource.resource_name]
				if (setResourceConfig && newResource) {
					newResource.resource_id = resource.resource_id
					newResource.resource_type = resource.resource_type
				}
			}),
		)

		if (pendingResources === pageResources) {
			resources.value = pageResources
		}
	}

	async function addPageResource(resource: Resource, pageResources: Record<string, any>) {
		return resourceScope.run(() => {
			if (!usesDataSourceV2()) {
				return addLegacyPageResource(resource, pageResources, {
					getEvaluatedFilters,
					getAPIParams,
					getTransforms,
					getSuccessErrorHandlers,
					getWhitelistedMethods,
					resolveDocnameFromFilters,
				})
			}
			switch (resource.resource_type) {
				case "Document":
					return addDocumentResource(resource, pageResources)
				case "Document List":
					pageResources[resource.resource_name] = getListResource(resource)
					break
				case "API Resource":
					pageResources[resource.resource_name] = getAPIResource(resource)
					break
			}
		})
	}

	function getListResource(resource: DocumentListResource) {
		let fields = []
		if ("fields" in resource && typeof resource.fields === "string") {
			fields = JSON.parse(resource.fields)
		}

		return useList({
			doctype: resource.document_type,
			fields: fields.length ? fields : ["*"],
			filters: () => getEvaluatedFilters(resource.filters) || {},
			orderBy: resource.sort_field ? `${resource.sort_field} ${resource.sort_order}` : undefined,
			limit: resource.limit ?? undefined,
			// bindings read `data` before the first response
			initialData: [],
			...getFetchTriggers(resource),
			...getTransforms(resource),
			...getSuccessErrorHandlers(resource),
		})
	}

	function getAPIResource(resource: APIResource) {
		// Evaluation returns a new object each time. A request with a body is sent again when
		// its params object changes, so keep the same object until a value changes.
		let lastParams: Record<string, any> | undefined
		const params = computed(() => {
			const evaluated = getAPIParams(resource.params) ?? undefined
			if (JSON.stringify(evaluated) !== JSON.stringify(lastParams)) lastParams = evaluated
			return lastParams
		})
		return useCall({
			url: getAPIv2URL(resource.url),
			method: resource.method,
			params: () => params.value,
			...getFetchTriggers(resource),
			...getTransforms(resource),
			...getSuccessErrorHandlers(resource),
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

	const addDocumentResource = async (resource: DocumentResource, pageResources: Record<string, any>) => {
		function getDocumentResource(name?: string) {
			const doc = useDoc({
				doctype: resource.document_type,
				name: name || "",
				immediate: Boolean(resource.auto),
				methods: getWhitelistedMethods(resource),
				...getTransforms(resource),
			})
			if (resource.on_success) {
				doc.onSuccess((data: DataResult) => handleSuccess(resource.on_success!, data))
			}
			if (resource.on_error) {
				watch(
					() => doc.error,
					(error: unknown) => error && handleError(resource.on_error!, error),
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
			const docname = await resolveDocnameFromFilters(resource, currentFilters)
			if (request !== latestRequest) return
			if (!docname) {
				pageResources[resource.resource_name] = undefined
				return
			}
			const doc: Record<string, any> = resourceScope.run(() => getDocumentResource(docname))!
			// carry over the editor's config stamps (see setResourceConfig in setPageResources)
			const oldDoc = pageResources[resource.resource_name]
			if (oldDoc?.resource_id) {
				doc.resource_id = oldDoc.resource_id
				doc.resource_type = oldDoc.resource_type
			}
			pageResources[resource.resource_name] = doc
		}

		const filters = computed(() => getEvaluatedFilters(resource.filters) || {})
		watch(
			() => JSON.stringify(filters.value),
			() => loadDoc(filters.value),
		)
		await loadDoc(filters.value)
	}

	const getEvaluatedFilters = (filters: Filters | null = null) => {
		if (!filters) return
		if (typeof filters === "string") {
			filters = JSON.parse(filters)
		}

		const evaluatedFilters: Partial<Filters> = {}

		for (const key in filters) {
			const raw = filters[key]
			if (Array.isArray(raw)) {
				// A list filter is [operator, value] and Frappe unpacks exactly that pair —
				// the operator must survive to the wire (stripping it turned "!=" and
				// "not in" filters into equality/bare lists). A flat [op, v1, v2, ...] is
				// a malformed multi-value filter from older saves — recover it.
				const operator = raw[0]
				const value = raw.length > 2 ? raw.slice(1) : raw[1]
				const evaluated = evaluateFilterValue(value)
				evaluatedFilters[key] = evaluated === undefined ? undefined : [operator, evaluated]
			} else {
				evaluatedFilters[key] = evaluateFilterValue(raw)
			}
		}

		return evaluatedFilters
	}

	const evaluateFilterValue = (value: any): any => {
		if (Array.isArray(value)) {
			return value.map((item) => evaluateFilterValue(item)).filter((item) => item !== undefined)
		}
		if (isDynamicValue(value)) {
			// null ?? undefined → undefined, so nullish filters get dropped on serialization
			return getDynamicValue(value, {}) ?? undefined
		}
		return value
	}

	function getAPIParams(params: Record<string, any> | string | null = null) {
		if (!params) return null
		if (typeof params === "string") {
			params = JSON.parse(params)
		}
		// evaluate on a copy: evaluation re-runs on every context change and must not bake values into the config
		const evaluated: Record<string, any> = { ...(params as Record<string, any>) }
		Object.entries(evaluated).forEach(([key, value]) => {
			if (isDynamicValue(value)) {
				// null ?? undefined → undefined, so nullish params get dropped on serialization
				evaluated[key] = getDynamicValue(value, {}) ?? undefined
			}
		})
		return evaluated
	}

	const resolveDocnameFromFilters = async (resource: DocumentResource, filters: Partial<Filters>) => {
		// the common `name = {{ route.params.id }}` case resolves to the docname itself — no server lookup needed
		const keys = Object.keys(filters)
		if (keys.length === 1 && keys[0] === "name") {
			const name = filters.name as unknown
			if (typeof name === "string") return name
			if (Array.isArray(name) && name[0] === "=") return name[1]
		}
		// other filters (e.g. category = tech) need a lookup for one matching doc's name
		const matches = resourceScope.run(() =>
			useCall({
				url: `/api/v2/document/${resource.document_type}`,
				params: { fields: ["name"], filters, limit: 1 },
				immediate: false,
			}),
		)!
		return (await matches.execute())?.[0]?.name
	}

	const getTransforms = (resource: Resource) => {
		if (!resource.transform) return {}
		return {
			transform: (data: any) => {
				try {
					const context = { ...scriptContext.value, data }
					const transformFn = new Function(
						"ctx",
						`with(ctx) {
							${resource.transform}
							return transform(data);
						}`,
					)
					return transformFn(context)
				} catch (error) {
					console.error(`Error executing transform: ${resource.transform}`, error)
					return data
				}
			},
		}
	}

	const getSuccessErrorHandlers = (resource: Resource) => {
		const handlers: Record<string, Function> = {}
		if (resource.on_success) {
			handlers["onSuccess"] = (data: DataResult) => {
				return handleSuccess(resource.on_success!, data)
			}
		}
		if (resource.on_error) {
			handlers["onError"] = (error: any) => {
				return handleError(resource.on_error!, error)
			}
		}
		return handlers
	}

	const getWhitelistedMethods = (resource: DocumentResource) => {
		if (resource.whitelisted_methods) {
			let whitelisted_methods = resource.whitelisted_methods
			if (typeof resource.whitelisted_methods === "string") {
				whitelisted_methods = JSON.parse(resource.whitelisted_methods)
			}
			const methods: Record<string, string> = {}
			whitelisted_methods.forEach((method: string) => methods[method] = method)
			return methods
		}
		return {}
	}

	function stopResourceEffects() {
		resourceScope.stop()
		resourceScope = effectScope(true)
	}

	function teardownPage() {
		stopResourceEffects()
		// Changing the setup version unmounts the host and cleans up the script's effects.
		setPageSetup(null)
		pageScriptLoaded = false
	}

	// VARIABLES
	async function setPageVariables(page: StudioPage, preloadedVariables?: Variable[]) {
		let variableRows = preloadedVariables
		if (!variableRows) {
			studioVariables.filters = { parent: page.name }
			await studioVariables.reload()
			variableRows = studioVariables.data as Variable[]
		}
		variables.value = {}

		variableRows.map((variable: Variable) => {
			variables.value[variable.variable_name] = getInitialVariableValue(variable)
		})
	}

	function getValueFromVariable(variablePath: string, localContext: ExpressionEvaluationContext = {}) {
		const [name, ...path] = getVariablePathParts(variablePath)
		const value = findValue(name, [localContext, pageScriptBindings.value, variables.value])
		return path.reduce((current, key) => (current && typeof current === "object" ? current[key] : null), value)
	}

	// `componentBindings` is what the script of the enclosing Studio Component returned. The local
	// context holds the same names as plain values, so a write must reach the ref.
	function setValueInVariable(
		variablePath: string,
		value: any,
		localContext?: ExpressionEvaluationContext,
		componentBindings?: Record<string, any>,
	) {
		const pathParts = getVariablePathParts(variablePath)
		const rootKey = pathParts[0]
		if (setValueInBinding(componentBindings?.[rootKey], pathParts, value)) return
		if (localContext && localContext[rootKey] !== undefined) {
			setValueInObject(localContext, pathParts, value)
			return
		}
		if (setValueInBinding(pageScriptBindings.value[rootKey], pathParts, value)) return
		setValueInObject(variables.value, pathParts, value)
	}

	function setValueInBinding(binding: unknown, pathParts: string[], value: any): boolean {
		const fieldPath = pathParts.slice(1)
		if (isRef(binding)) {
			if (fieldPath.length) setValueInObject(binding.value as Record<string, any>, fieldPath, value)
			else binding.value = value
			return true
		}
		if (fieldPath.length && binding && typeof binding === "object") {
			setValueInObject(binding as Record<string, any>, fieldPath, value)
			return true
		}
		return false
	}

	// the Variables menu saves a dot path such as `rows.0.name`, which is not a JS member chain
	function getVariablePathParts(variablePath: string): string[] {
		return getPathParts(variablePath) ?? variablePath.split(".")
	}

	// PAGE SCRIPT
	// Load a setup(context) module from the app build or compile page.script in the browser.
	// PageScriptHost calls setup() later, during component setup, so Vue lifecycle hooks work.
	async function loadPageScript(page: StudioPage) {
		currentPageName.value = page.name
		pageScriptLoaded = false
		try {
			setPageSetup((await loadPageSetupModule(page))?.default)
		} catch (error) {
			setPageSetup(null)
			reportPageScriptError(error)
		}
		pageScriptLoaded = true
	}

	async function loadPageSetupModule(page: StudioPage): Promise<Record<string, any> | null> {
		if (hasBuiltPageScript(page.name)) return loadBuiltPageScript(page.name)
		if (!page.script?.trim()) return null
		return compilePageScript(page)
	}

	// Changing the version remounts the host, cleaning up the previous script before running the new one.
	function setPageSetup(setup: unknown) {
		pageSetup.value = typeof setup === "function" ? (setup as Function) : null
		pageScriptBindings.value = {}
		pageScriptError.value = null
		reportedBindingErrors.clear()
		pageScriptReady.value = false
		pageScriptVersion.value++
	}

	// PageScriptHost calls this during component setup with live resources, variables and routing.
	// Hooks and effects registered synchronously belong to that host. After an await, the page
	// script no longer has an active component instance for automatic registration and cleanup.
	function runPageSetup() {
		const setup = pageSetup.value
		const version = pageScriptVersion.value
		if (!setup) return applyPageScriptBindings({}, version)

		try {
			const bindings = setup(scriptContext.value)
			if (bindings instanceof Promise) {
				bindings.then(
					(resolved) => applyPageScriptBindings(resolved, version),
					(error) => failPageScript(error, version),
				)
			} else {
				applyPageScriptBindings(bindings, version)
			}
		} catch (error) {
			failPageScript(error, version)
		}
	}

	// Ignore async results from a script that has already been replaced.
	function applyPageScriptBindings(bindings: unknown, version: number) {
		if (version !== pageScriptVersion.value) return
		pageScriptBindings.value = (bindings as Record<string, any>) || {}
		pageScriptReady.value = true
	}

	function failPageScript(error: unknown, version: number) {
		if (version !== pageScriptVersion.value) return
		reportPageScriptError(error)
		pageScriptReady.value = true
	}

	function reportPageScriptError(error: unknown) {
		console.error("Error running page script", error)
		pageScriptError.value = error instanceof Error ? error.message : String(error)
	}

	// Hot updates replace setup and remount its host without reloading the page.
	function applyPageScriptHotUpdate(pageName: string, setup: unknown) {
		if (currentPageName.value !== pageName) return
		setPageSetup(setup)
	}

	// SCRIPT CONTEXTS
	const appGlobals = {
		get boot() {
			return boot ?? window.boot
		},
	}
	const contextValues = {
		socket,
		get route() {
			return unref(routeObject.value)
		},
		get router() {
			return routerObject.value
		},
	}

	// Look up names on demand so each binding tracks only the values it reads.
	// Spreading the sources would make every variable a dependency of every binding.
	function getEvaluationContext(localContext: ExpressionEvaluationContext = {}) {
		const sources = [
			localContext,
			contextValues,
			globalUtils,
			pageScriptBindings.value,
			resources.value,
			variables.value,
			appGlobals,
		]
		return new Proxy(
			{},
			{
				has: (_, name) => sources.some((source) => hasOwnProperty(source, name)) || name in Object.prototype,
				get: (_, name) => findValue(name, sources),
			},
		)
	}

	// Base context for every script scope — event/success/error handlers, function-value props, and page-script setup
	const scriptContext = computed(() => {
		const variablesRefs = toRefs(variables.value)
		// Resources and currentRoute are proxies so scripts can destructure them once and still see the current values
		return {
			...appGlobals,
			...variablesRefs,
			...currentResourceProxies(),
			...pageScriptBindings.value,
			...globalUtils,
			socket,
			route: currentRoute,
			router: routerObject.value,
		}
	})

	const resourceProxies: Record<string, any> = {}
	function currentResourceProxies() {
		const proxies: Record<string, any> = {}
		for (const name in resources.value) {
			resourceProxies[name] ??= proxyToCurrent(() => resources.value[name])
			proxies[name] = resourceProxies[name]
		}
		return proxies
	}

	const currentRoute = proxyToCurrent(() => unref(routeObject.value))

	function proxyToCurrent(getCurrent: () => any) {
		return new Proxy(
			{},
			{
				get: (_, key) => getCurrent()?.[key],
				has: (_, key) => key in (getCurrent() || {}),
				set: (_, key, value) => {
					const target = getCurrent()
					if (target) target[key] = value
					return true
				},
				ownKeys: () => Reflect.ownKeys(getCurrent() || {}),
				getOwnPropertyDescriptor: (_, key) => {
					const target = getCurrent()
					if (target && key in target) return { enumerable: true, configurable: true, value: target[key] }
				},
			},
		)
	}

	// EXPRESSION EVALUATION
	function getDynamicValue(value: string, localContext: ExpressionEvaluationContext) {
		let result = ""
		let lastIndex = 0

		if (!isDynamicValue(value)) {
			return evaluateExpression(value, localContext)
		}

		// Find all dynamic expressions in the prop value
		const matches = value.matchAll(DYNAMIC_EXPRESSION_CONTENT_REGEX)

		// Evaluate each dynamic expression and add it to the result
		for (const match of matches) {
			const expression = match[1].trim()
			const dynamicValue = evaluateExpression(expression, localContext)

			if (dynamicValue !== null && typeof dynamicValue === "object") {
				// for proptype as object, return the evaluated object as is
				// TODO: handle this more explicitly by checking the actual prop type
				return dynamicValue
			}

			// If the whole value is a single dynamic expression, return the normalized evaluated value
			// e.g. value === "{{ showTooltip }}" should return boolean true/false if appropriate
			if (match[0] === value.trim()) {
				return normalizeDynamicValue(dynamicValue)
			}

			// Append the static part of the string
			result += value.slice(lastIndex, match.index)
			// Append the evaluated dynamic value, treating null/undefined as empty
			result += dynamicValue != null ? String(dynamicValue) : ""
			// update lastIndex to the end of the current match
			lastIndex = match.index + match[0].length
		}

		// Append the final static part of the string
		result += value.slice(lastIndex)
		return result || undefined
	}

	function evaluateDynamicValues(value: string | object | number, localContext: ExpressionEvaluationContext = {}): any {
		/* recurse into arrays/objects and evaluate dynamic expressions */
		if (typeof value === "string") {
			if (isDynamicValue(value)) {
				return getDynamicValue(value, localContext)
			}
			if (isFunctionExpression(value)) {
				const func = stringToFunction(value, localContext)
				if (typeof func === "function") {
					return func
				}
			}
			return value
		}

		if (Array.isArray(value)) {
			return value.map((item) => evaluateDynamicValues(item, localContext))
		}

		if (value !== null && typeof value === "object") {
			const result: Record<string, any> = {}
			for (const [key, val] of Object.entries(value)) {
				result[key] = evaluateDynamicValues(val, localContext)
			}
			return result
		}

		return value
	}

	let pageScriptLoaded = false
	const reportedBindingErrors = new Set<string>()
	function evaluateExpression(expression: string, localContext: ExpressionEvaluationContext) {
		try {
			const context = getEvaluationContext(localContext)
			// Replace dot notation with optional chaining via AST
			const safeExpression = toOptionalChaining(expression)

			// Create a function that takes the context as an argument
			const func = new Function('context', `
				with (context || {}) {
					return ${safeExpression};
				}
			`)

			return func(context)
		} catch (error) {
			// Bindings also run before the page script has loaded and returned its values, so a
			// failure then is not a mistake. A binding runs on every render, so report each
			// failure once.
			const failure = `${expression}\n${error}`
			if (pageScriptLoaded && pageScriptReady.value && !reportedBindingErrors.has(failure)) {
				reportedBindingErrors.add(failure)
				console.error(`Error evaluating expression: ${expression}`, error)
			}
			return undefined
		}
	}

	function stringToFunction(value: string, localContext: Record<string, any>): Function | string {
		/**
		 * Convert a function string to an actual function
		 * Used for component props that have function values
		 */

		try {
			const fn = new Function(
				"h",
				...Object.keys(registeredComponents),
				...Object.keys(scriptContext.value),
				...Object.keys(localContext),
				`return (${value})`
			)
			return fn(h, ...Object.values(registeredComponents), ...Object.values(scriptContext.value), ...Object.values(localContext))
		} catch (e) {
			return value
		}
	}

	// EVENT SCRIPTS
	function executeUserScript(
		script: string,
		slotScope?: Record<string, any>,
		componentContext?: Record<string, any>,
		eventArgs?: any[],
	) {
		try {
			const context = { ...scriptContext.value, ...slotScope, ...componentContext, eventArgs }

			const scriptToExecute = `
				with (context) {
				${script}
				if (typeof handleEvent === "function") {
					return handleEvent(...(context.eventArgs || []));
				}
				}
			`;
			const scriptFunction = new Function("context", scriptToExecute);
			return scriptFunction(context);
		} catch (error) {
			console.error(`Error executing the script: ${script}`, error)
		}
	}

	function handleSuccess(
		script: string,
		data: DataResult,
		slotScope?: Record<string, any>,
		componentContext?: Record<string, any>,
		eventArgs?: any[],
	) {
		try {
			const context = {
				...scriptContext.value,
				...slotScope,
				...componentContext,
				eventArgs,
				data,
			}

			const successFn = new Function(
				"ctx",
				`with(ctx) {
					${script}
					return onSuccess(data);
				}`,
			)
			return successFn(context)
		} catch (error) {
			console.error(`Error executing success script: ${script}`, error)
		}
	}

	function handleError(
		script: string,
		error: any,
		slotScope?: Record<string, any>,
		componentContext?: Record<string, any>,
		eventArgs?: any[],
	) {
		try {
			const context = {
				...scriptContext.value,
				...slotScope,
				...componentContext,
				eventArgs,
				error,
			}

			const errorFn = new Function(
				"ctx",
				`with(ctx) {
					${script}
					return onError(error);
				}`,
			)
			return errorFn(context)
		} catch (err) {
			console.error(`Error executing error script: ${script}`, err)
		}
	}

	return reactive({
		// resources
		resources,
		setPageResources,
		teardownPage,
		// variables
		variables,
		setPageVariables,
		getValueFromVariable,
		setValueInVariable,
		// page script
		pageScriptBindings,
		pageScriptTemplateBindings,
		pageScriptError,
		pageScriptVersion,
		pageScriptReady,
		loadPageScript,
		runPageSetup,
		applyPageScriptHotUpdate,
		// code execution
		scriptContext,
		getDynamicValue,
		evaluateDynamicValues,
		executeUserScript,
		handleSuccess,
		handleError,
		getAPIParams,
		stringToFunction,
	})
}

export type PageScope = ReturnType<typeof createPageScope>

// Prefer the first source that owns the name; fall back to Object.prototype
// for inherited names such as toString, as a plain object would.
function findValue(name: string | symbol, sources: Record<PropertyKey, any>[]) {
	for (const source of sources) {
		if (hasOwnProperty(source, name)) {
			return unref(source[name])
		}
	}

	return Reflect.get(Object.prototype, name)
}

// `in` lets Vue track names added later; the own-property check prevents inherited names
// such as valueOf from hiding a variable with the same name.
function hasOwnProperty(source: object, name: string | symbol) {
	if (!(name in source)) return false

	return Object.prototype.hasOwnProperty.call(source, name)
}
