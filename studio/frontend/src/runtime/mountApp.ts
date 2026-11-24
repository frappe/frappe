import { createApp, type App } from "vue"
import { createPinia, disposePinia } from "pinia"
import { resourcesPlugin } from "frappe-ui"
import "@/runtime/setupFrappeUIResource"
import AppRenderer from "@/runtime/AppRenderer.vue"
import ErrorPage from "@/runtime/pages/ErrorPage.vue"
import { createAppRouter, type RendererApp, type RouterConfig } from "@/runtime/router/app_router"
import { initSocket } from "@/runtime/socket"
import { disposePageLoader } from "@/runtime/pages/pageLoader"
import type { Socket } from "socket.io-client"

export type InstallOptions = {
	setup?: (vueApp: App) => void
	socket?: Socket | null
	boot?: Record<string, unknown>
}

export type MountOptions = InstallOptions & {
	app: RendererApp
	prepare?: (vueApp: App) => Promise<RouterConfig | undefined>
}

export function installApp(vueApp: App, { setup, socket: suppliedSocket, boot }: InstallOptions): () => void {
	const socket = suppliedSocket === undefined ? initSocket() : suppliedSocket
	const pinia = createPinia()
	vueApp.use(pinia)
	vueApp.provide("vueApp", vueApp)
	vueApp.use(resourcesPlugin)
	vueApp.provide("socket", socket)
	vueApp.provide("boot", boot)
	setup?.(vueApp)
	vueApp.provide("appComponents", vueApp._context.components)
	return () => {
		disposePinia(pinia)
		if (suppliedSocket === undefined) socket?.disconnect()
	}
}

export async function mountApp(
	el: Element | string,
	{ app, prepare, ...options }: MountOptions,
): Promise<() => void> {
	const vueApp = createApp(AppRenderer)
	const dispose = installApp(vueApp, options)

	try {
		const router = await createAppRouter(await prepare?.(vueApp), app)
		vueApp.use(router).mount(el)
		return () => {
			disposePageLoader(router)
			vueApp.unmount()
			dispose()
		}
	} catch (error) {
		console.error(error)
		const errorApp = createApp(ErrorPage, { error })
		errorApp.mount(el)
		return () => {
			errorApp.unmount()
			dispose()
		}
	}
}
