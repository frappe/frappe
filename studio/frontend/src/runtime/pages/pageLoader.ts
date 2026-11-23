import { shallowRef, watch, type ShallowRef } from "vue"
import { useRouter, type Router, type RouteLocationNormalized } from "vue-router"
import { fetchAppPage } from "@/runtime/utils/helpers"
import { getBlockInstance } from "@/runtime/utils/serializer"
import { createPageScope, type PageScope } from "@/runtime/pages/pageScope"
import useComponentStore from "@/runtime/stores/componentStore"
import type { StudioPage } from "@/runtime/types/Studio/StudioPage"
import type Block from "@/runtime/utils/block"

export type LoadedPage = {
	page: StudioPage
	scope: PageScope
	pageRoute: ShallowRef<RouteLocationNormalized>
	root: Block
}

const loadedPages = new Map<string, LoadedPage>()
let latestNavigation = 0

// beforeResolve guard: load the next page before the navigation completes. The page being left
// stays untouched meanwhile, and the new page mounts with every binding already resolved.
export async function loadPage(router: Router, to: RouteLocationNormalized, from: RouteLocationNormalized) {
	const navigation = ++latestNavigation
	const pageName = to.meta.pageName as string | undefined
	if (!pageName) return
	// same page, new params: the mounted page follows its route. A forced replace (preview reload) loads afresh.
	if (pageName === from.meta.pageName && to.fullPath !== from.fullPath) return

	const appName = to.meta.appName as string
	const page = await fetchAppPage(appName, pageName, Boolean(window.is_preview))
	if (navigation !== latestNavigation) return
	if (!page) return redirectToNotFound(router, to)

	const pageRoute = shallowRef(to)
	const scope = createPageScope(pageRoute, shallowRef(router))
	try {
		await scope.setPageVariables(page, page.variables)
		await scope.setPageResources(page, false, page.resources)
		if (navigation !== latestNavigation) return scope.teardownPage()
		await scope.loadPageScript(page)
		if (navigation !== latestNavigation) return scope.teardownPage()
		// before the block tree, so no block fetches its component (Guests can't read Studio Component)
		const componentStore = useComponentStore()
		componentStore.setStudioApp(appName)
		await componentStore.setComponents(page.components || [])
		if (navigation !== latestNavigation) return scope.teardownPage()
		const root = getBlockInstance(JSON.parse(page.blocks)[0])
		loadedPages.set(to.fullPath, { page, scope, pageRoute, root })
	} catch (error) {
		scope.teardownPage()
		throw error
	}
}

// afterEach: a navigation that did not go through drops the page it loaded
export function discardPage(to: RouteLocationNormalized, failure: unknown) {
	if (!failure) return
	loadedPages.get(to.fullPath)?.scope.teardownPage()
	loadedPages.delete(to.fullPath)
}

// AppPage setup: hand over the page loaded for the current route
export function useLoadedPage(): LoadedPage {
	const router = useRouter()
	const fullPath = router.currentRoute.value.fullPath
	const loaded = loadedPages.get(fullPath)
	if (!loaded) throw new Error(`No page was loaded for ${fullPath}`)
	loadedPages.delete(fullPath)
	// the page's own route follows param changes on this page only, so leaving it never refetches
	// its resources with the next page's params
	watch(router.currentRoute, (to) => {
		if (to.meta.pageName === loaded.page.name) loaded.pageRoute.value = to
	})
	return loaded
}

function redirectToNotFound(router: Router, to: RouteLocationNormalized) {
	if (!router.hasRoute("Not Found")) return false
	return {
		name: "Not Found",
		params: { pathMatch: to.path.slice(1).split("/") },
		query: to.query,
		hash: to.hash,
		replace: true,
	}
}
