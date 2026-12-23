import type { App } from "vue"
import { createMemoryHistory } from "vue-router"
import { frappeRequest } from "frappe-ui"
import { mountVueIsland } from "@framework/ui/island"
import StudioIsland from "@/runtime/StudioIsland.vue"
import { installApp } from "@/runtime/mountApp"
import { mountAppStyles } from "@/runtime/data/builtAppStyles"
import { createAppRouter, type RendererApp, type RouterConfig } from "@/runtime/router/app_router"
import { disposePageLoader } from "@/runtime/pages/pageLoader"
import { islandPath, type IslandRoute } from "@/runtime/utils/islandRoute"

type IslandContext = {
	host?: Record<string, any>
	props?: IslandRoute & Record<string, unknown>
	styles?: string[]
}

type IslandOptions = {
	appName: string
	setup: (vueApp: App) => void
	routerConfig?: RouterConfig
}

export async function mountIsland(
	el: HTMLElement,
	context: IslandContext,
	{ appName, setup, routerConfig }: IslandOptions,
) {
	const app: RendererApp = await frappeRequest({
		url: "/api/method/frappe.studio.api.get_island_app",
		method: "GET",
		params: { app_name: appName },
	})
	const history = createMemoryHistory()
	history.replace(islandPath(context.props || {}))
	// an app without a router file uses Studio's routing, never a router file the host page names
	const router = await createAppRouter(routerConfig ?? {}, { ...app, history })

	let dispose = () => {}
	const island = await mountVueIsland(el, {
		...context,
		component: StudioIsland,
		router,
		configure: (vueApp: App) => {
			dispose = installApp(vueApp, { setup, socket: context.host?.socket ?? null, boot: app.boot ?? {} })
		},
	}).catch((error) => {
		disposePageLoader(router)
		dispose()
		throw error
	})
	const stopStyles = mountAppStyles(island.shadow_root)
	return {
		update: island.update,
		unmount() {
			stopStyles()
			disposePageLoader(router)
			island.unmount()
			dispose()
		},
	}
}
