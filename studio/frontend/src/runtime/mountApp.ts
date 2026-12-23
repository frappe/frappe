import { createApp, type App } from "vue"
import { createPinia, disposePinia } from "pinia"
import { resourcesPlugin } from "frappe-ui"
import "@/runtime/setupFrappeUIResource"
import AppRenderer from "@/runtime/AppRenderer.vue"
import ErrorPage from "@/runtime/pages/ErrorPage.vue"
import { createAppRouter, type RendererApp, type RouterConfig } from "@/runtime/router/app_router"
import { initSocket } from "@/runtime/socket"
import type { Socket } from "socket.io-client"

type InstallOptions = {
	setup: (vueApp: App) => void
	socket: Socket | null
	boot?: Record<string, unknown>
}

type MountOptions = {
	app: RendererApp
	setup: (vueApp: App) => void
	prepare: (vueApp: App) => Promise<RouterConfig | undefined>
}

export async function mountApp(el: string, { app, setup, prepare }: MountOptions) {
	const vueApp = createApp(AppRenderer)
	installApp(vueApp, { setup, socket: initSocket() })

	try {
		const router = await createAppRouter(await prepare(vueApp), app)
		vueApp.use(router).mount(el)
	} catch (error) {
		console.error(error)
		createApp(ErrorPage, { error }).mount(el)
	}
}

/** Returns a function that disposes the app's stores. */
export function installApp(vueApp: App, { setup, socket, boot }: InstallOptions) {
	const pinia = createPinia()
	vueApp.use(pinia)
	vueApp.use(resourcesPlugin)
	vueApp.provide("vueApp", vueApp)
	vueApp.provide("socket", socket)
	vueApp.provide("boot", boot)
	setup(vueApp)
	vueApp.provide("appComponents", vueApp._context.components)
	return () => disposePinia(pinia)
}
