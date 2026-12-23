import { ref, inject, onMounted, onBeforeUnmount } from "vue"
import { useRouter } from "vue-router"
import { useDebounceFn } from "@vueuse/core"

import { reloadCustomVueComponents } from "@/runtime/utils/customVueComponents"
import { reloadAppRuntime } from "@/runtime/browserRuntime/appRuntime"
import useComponentStore from "@/runtime/stores/componentStore"

// Re-render the preview when the open page changes in the DB — an editor save, an AI edit, or a disk
// edit synced by the watcher (studio_doc_update from studio/realtime.py). Returns a revision that
// bumps once the page has been re-prepared, so it remounts; debounced so a burst of autosaves
// coalesces into one reload.
export function useLivePreview() {
	const socket = inject<any>("socket")
	const registeredComponents = inject<Record<string, any>>("appComponents", {})
	const router = useRouter()
	const revision = ref(0)

	async function remountPage() {
		const { path, query, hash } = router.currentRoute.value
		const failure = await router.replace({ path, query, hash, force: true })
		if (!failure) revision.value++
	}

	const reloadPage = useDebounceFn(async (pageName: string) => {
		if (router.currentRoute.value.meta.pageName !== pageName) return
		await remountPage()
	}, 300)

	// Reload source before remounting the page after a stored file changes.
	const reloadAppFiles = useDebounceFn(async () => {
		await reloadAppRuntime()
		await useComponentStore().reloadComponentScripts()
		await remountPage()
	}, 300)

	const onDocUpdate = (info: any) => {
		if (info?.doctype === "Studio Component") {
			useComponentStore().reloadComponentDoc(info.name)
		} else if (info?.doctype === "Studio Page" && info?.name === router.currentRoute.value.meta.pageName) {
			reloadPage(info.name)
		} else if (
			info?.doctype === "Studio App File" &&
			window.is_db_app &&
			info?.studio_app === window.app_name
		) {
			reloadAppFiles()
		}
	}

	// a custom .vue component was added/removed/renamed in a studio folder (Vite emits this in dev;
	// content edits hot-reload on their own). Re-register so the preview picks it up.
	const onCustomComponentsChanged = () =>
		reloadCustomVueComponents((window as any).frappe_app, (window as any).app_name, registeredComponents)

	onMounted(() => {
		socket?.on("studio_doc_update", onDocUpdate)
		import.meta.hot?.on("studio:custom-components-changed", onCustomComponentsChanged)
	})
	onBeforeUnmount(() => {
		socket?.off("studio_doc_update", onDocUpdate)
		import.meta.hot?.off("studio:custom-components-changed", onCustomComponentsChanged)
	})
	return revision
}
