import { defineStore } from "pinia"
import {
	ref,
	shallowRef,
	inject,
	getCurrentInstance,
	onScopeDispose,
	type ComputedRef,
	type InjectionKey,
} from "vue"
import type { Router } from "vue-router"
import { onPageScriptHotUpdate } from "@/runtime/data/studioPageScripts"
import { createPageScope, type PageScope } from "@/runtime/pages/pageScope"
import type { DataSourceVersion } from "@/runtime/pages/dataSources/types"

// The editor's page scope. Rendered apps give each page its own (see AppPage.vue).
const useCodeStore = defineStore("codeStore", () => {
	const routeObject = ref<ComputedRef>()
	const routerObject = ref<Router | Readonly<Router>>()
	// the editor sets this from the open app's "Data Source Version" setting
	const dataSourceVersion = ref<DataSourceVersion>()
	const pageScope = shallowRef(
		createPageScope(
			routeObject,
			routerObject,
			dataSourceVersion,
			inject("appComponents", {}),
			inject("socket", null),
		),
	)

	onScopeDispose(
		onPageScriptHotUpdate((pageName, setup) => pageScope.value.applyPageScriptHotUpdate(pageName, setup)),
	)

	return {
		setRouteObject: (route: ComputedRef) => (routeObject.value = route),
		setRouterObject: (router: Router | Readonly<Router>) => (routerObject.value = router),
		routeObject,
		routerObject,
		dataSourceVersion,
		pageScope,
	}
})

export const pageScopeKey: InjectionKey<PageScope> = Symbol("pageScope")

export function usePageScope(): PageScope {
	// inject() warns outside a component; stores and tests call this from plain functions
	const provided = getCurrentInstance() ? inject(pageScopeKey, null) : null
	return provided ?? useCodeStore().pageScope
}

export default useCodeStore
