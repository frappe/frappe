import { inject, ref, nextTick, computed, toRaw, shallowReadonly, watch } from "vue"
import { useDark, useDebounceFn, useStorage, useToggle } from "@vueuse/core"
import router from "@/router/studio_router"
import { createEditorAppRouter } from "@/router/editor_app_router"
import { defineStore } from "pinia"

import { fetchApp, fetchPage, confirm, getRouteVariables, getInitialVariableValue } from "@/utils/helpers"
import { getBlockInstance, getBlockCopyWithoutParent, jsToJson } from "@/runtime/utils/serializer"
import { getRootBlock } from "@/utils/blockTemplate"
import { studioPages } from "@/data/studioPages"
import { studioApps } from "@/data/studioApps"
import { studioVariables } from "@/runtime/data/studioVariables"

import Block from "@/runtime/utils/block"
import useCanvasStore from "@/stores/canvasStore"
import useCodeStore, { usePageScope } from "@/runtime/stores/codeStore"
import { reloadCustomVueComponents } from "@/runtime/utils/customVueComponents"
import { registerStudioPageScripts, unregisterStudioPageScripts } from "@/runtime/data/studioPageScripts"
import {
	registerStudioComponentScripts,
	unregisterStudioComponentScripts,
} from "@/runtime/data/studioComponentScripts"
import useComponentStore from "@/runtime/stores/componentStore"
import { loadStudioComponents } from "@/data/studioComponents"
import { loadAppRuntime, reloadAppRuntime, unloadAppRuntime } from "@/runtime/browserRuntime/appRuntime"
import { registerCustomComponentPaths } from "@/utils/componentSlots"
import type { CustomVueComponentMeta } from "@/runtime/types/vue"

import type { StudioApp } from "@/types/Studio/StudioApp"
import type { StudioPage } from "@/runtime/types/Studio/StudioPage"
import type { PageCopy } from "@/utils/blockCopyPaste"
import type {
	BlockOptions,
	LeftPanelOptions,
	RightPanelOptions,
	leftPanelComponentTabOptions,
	SettingsTab,
	StudioMode,
} from "@/types"
import ComponentContextMenu from "@/components/ComponentContextMenu.vue"
import type ComponentLayers from "@/components/ComponentLayers.vue"
import type { Variable, VariableOption } from "@/runtime/types/Studio/StudioPageVariable"
import { toast, dialog } from "frappe-ui"
import { createResource, call } from "frappe-ui"

type PageFields = Partial<Pick<StudioPage, "page_title" | "tab_title" | "route" | "script" | "allow_guest">>

const PAGE_CHANGED_MESSAGE = "This page was changed outside the editor. Refresh to load the latest version."

const useStudioStore = defineStore("store", () => {
	const registeredComponents = inject<Record<string, any>>("appComponents", {})
	const studioLayout = useStorage(
		"studioLayout",
		{
			leftPanelWidth: 338,
			rightPanelWidth: 275,
			showLeftPanel: true,
			showRightPanel: true,
			leftPanelActiveTab: <LeftPanelOptions>"Add Component",
			leftPanelComponentTab: <leftPanelComponentTabOptions>"Standard",
			rightPanelActiveTab: <RightPanelOptions>"Properties",
		},
		localStorage,
		{ mergeDefaults: true },
	)
	/** The right panel tab a block opens on: a container's props and styles are one combined tab. */
	function focusRightPanelFor(block: Block) {
		studioLayout.value.rightPanelActiveTab =
			block.isRoot() || block.isText() || block.isContainer() ? "Styles" : "Properties"
	}

	const isDark = useDark({ attribute: "data-theme" })
	const toggleTheme = useToggle(isDark)
	const isCanvasDark = useStorage("studioCanvasDarkMode", false)
	const mode = ref<StudioMode>("select")
	const componentContextMenu = ref<InstanceType<typeof ComponentContextMenu> | null>(null)
	const activeLayers = ref<InstanceType<typeof ComponentLayers> | null>(null)

	// dialogs
	const showSearchBlock = ref(false)
	const showSettingsDialog = ref(false)
	const settingsTab = ref<SettingsTab>("app")
	const showPageOptions = ref(false)
	const showShortcutsDialog = ref(false)

	function openSettings(tab: SettingsTab) {
		settingsTab.value = tab
		showSettingsDialog.value = true
	}

	// studio apps
	const activeApp = ref<StudioApp | null>(null)
	const appPages = computed<Record<string, StudioPage>>(() => {
		const pages: Record<string, StudioPage> = {}
		studioPages.data?.forEach((page: StudioPage) => {
			pages[page.name] = page
		})
		return pages
	})
	const customVueComponents = ref<CustomVueComponentMeta[]>([])

	// cross-panel navigation
	const selectedVueFile = ref<string | null>(null)
	const selectedVueComponent = ref<string | null>(null)

	const selectedComponentScript = ref<string | null>(null)

	function navigateToCodeFile(studioFilePath: string) {
		studioLayout.value.leftPanelActiveTab = "Code"
		studioLayout.value.showLeftPanel = true
		selectedVueFile.value = studioFilePath
	}

	function navigateToComponentScript(componentId: string) {
		studioLayout.value.leftPanelActiveTab = "Code"
		studioLayout.value.showLeftPanel = true
		selectedComponentScript.value = componentId
	}

	function navigateToVueComponent(componentName: string) {
		studioLayout.value.leftPanelActiveTab = "Add Component"
		studioLayout.value.leftPanelComponentTab = "Custom"
		studioLayout.value.showLeftPanel = true
		selectedVueComponent.value = componentName
	}

	const showRouterEditor = ref(false)
	// Database apps can compile Studio App File source in the browser.
	const isDbApp = computed(() => activeApp.value?.is_standard === 0)

	async function setApp(appName: string) {
		const appDoc = await fetchApp(appName)
		if (!appDoc) return
		activeApp.value = appDoc
		useComponentStore().setStudioApp(appName)
		loadStudioComponents(appName)
		if (isDbApp.value) await loadAppRuntime(appName)
		else await unloadAppRuntime()
		await setAppBoot(appName)
		await setAppPages(appName)
		await setCustomComponents()
		await registerAppScripts()
	}

	// the canvas is not a rendered app page, so it asks for the app's studio_app_boot dict
	async function setAppBoot(appName: string) {
		try {
			window.boot = await call("frappe.studio.api.get_app_boot", { app_name: appName })
		} catch (error) {
			console.error("Failed to load app boot", error)
			window.boot = {}
		}
	}

	async function deleteApp(appName: string, appTitle: string) {
		if (!appName) return
		const confirmed = await confirm(`Are you sure you want to delete the app "${appTitle}"?`)
		if (confirmed) {
			studioApps.delete.submit(appName, {
				onSuccess() {
					if (activeApp.value?.name === appName) {
						router.replace({ name: "Home" })
					}
					toast.success(`App "${appTitle}" deleted`)
				},
				onError() {
					toast.error("An unexpected error occurred while deleting the app.")
				},
			})
		}
	}

	async function setAppPages(appName: string) {
		if (!appName) {
			return
		}
		studioPages.filters = { studio_app: appName }
		await studioPages.reload()
	}

	function updateActiveApp(key: string, value: string | number) {
		return studioApps.setValue.submit(
			{ name: activeApp.value?.name, [key]: value },
			{
				onSuccess(app: StudioApp) {
					if (app.name === activeApp.value?.name) activeApp.value = app
				},
			},
		)
	}

	async function deleteAppPage(appName: string, page: StudioPage) {
		const isHome = activeApp.value?.app_home === page.name
		if (isHome) {
			toast.error("Cannot delete this page because it is set as the App Home.")
			return
		}

		const confirmed = await confirm(`Are you sure you want to delete the page "${page.page_title}"?`)
		if (confirmed) {
			try {
				await studioPages.delete.submit(page.name)
				await setApp(appName)
				toast.success(`Page "${page.page_title}" deleted`)
			} catch (error) {
				toast.error("An unexpected error occurred while deleting the page.")
			}
		}
	}

	async function duplicateAppPage(appName: string, page: StudioPage) {
		toast.promise(
			createResource({
				url: "frappe.studio.doctype.studio_page.copy_paste_handler.duplicate_page",
				method: "POST",
				params: {
					page_name: page.name,
					app_name: appName,
				},
			}).fetch(),
			{
				loading: "Duplicating page",
				success: (page: StudioPage) => {
					// load page and refresh
					router.push({
						name: "StudioPage",
						params: { appID: appName, pageID: page.name },
					})
					return `Page "${page.page_title}" duplicated`
				},
			},
		)
	}

	async function pastePage(
		copy: PageCopy & { blocks: BlockOptions[] } & Record<string, any>,
		targetPage?: string,
	) {
		const appName = activeApp.value!.name
		const page: StudioPage = await call("frappe.studio.doctype.studio_page.copy_paste_handler.paste_page", {
			app_name: appName,
			page: copy,
			target_page: targetPage,
		})
		if (targetPage) {
			await setCustomComponents()
			await registerAppScripts()
			await setPage(targetPage)
			toast.success("Page replaced")
		} else {
			router.push({ name: "StudioPage", params: { appID: appName, pageID: page.name } })
			toast.success("Page created")
		}
	}

	function getAppPageRoute(pageName: string) {
		return Object.values(appPages.value).find((page) => page.name === pageName)?.route
	}

	// studio pages
	const activePage = ref<StudioPage | null>(null)
	const pageBlocks = ref<Block[]>([])
	const selectedPage = ref<string | null>(null)
	const savingPage = ref(false)
	const publishingPage = ref(false)
	const publishingApp = ref(false)
	const settingPage = ref(false)
	// set when a save is rejected because the page moved on in the DB (a disk sync or an AI edit)
	// after the editor loaded it. Autosave pauses until the user refreshes to the latest version.
	const pageConflict = ref(false)

	// design-time test values for dynamic route variables (e.g. { category: "tech" }), persists in localStorage
	const routeVariables = ref<Record<string, string>>({})

	async function setPage(pageName: string) {
		settingPage.value = true
		pageConflict.value = false
		savingPage.value = false
		pageScope.teardownPage()

		const page = await fetchPage(pageName)
		if (!page) {
			settingPage.value = false
			return
		}
		activePage.value = page
		loadRouteVariables(page)
		await setPageData(page)
		await pageScope.loadPageScript(page)

		const blocks = JSON.parse(page.draft_blocks || page.blocks || "[]")
		if (blocks.length === 0) {
			pageBlocks.value = [getRootBlock()]
		} else {
			pageBlocks.value = [getBlockInstance(blocks[0])]
		}
		selectedPage.value = page.name

		const canvasStore = useCanvasStore()
		canvasStore.resetFragments()
		canvasStore.activeCanvas?.setRootBlock(pageBlocks.value[0])
		canvasStore.activeCanvas?.clearSelection()

		nextTick(() => {
			settingPage.value = false
		})
	}

	function savePage(rootBlock?: Block) {
		if (rootBlock) {
			pageBlocks.value = [rootBlock]
		} else {
			const canvasStore = useCanvasStore()
			if (canvasStore?.activeCanvas) {
				pageBlocks.value = [canvasStore.activeCanvas.getRootBlock()]
			}
		}
		const pageData = jsToJson(pageBlocks.value.map((block) => getBlockCopyWithoutParent(block)))
		const savedPage = selectedPage.value

		return studioPages.runDocMethod
			.submit({
				name: savedPage,
				method: "save_draft",
				draft_blocks: pageData,
				known_modified: activePage.value?.modified,
			})
			.then((response: any) => {
				// a save that resolves after the user switched pages must not stamp this page's
				// timestamp/draft marker onto the newly opened one
				if (activePage.value?.name !== savedPage) return
				syncPageModified(response)
				// track that the page now has unpublished changes (drives the "Revert Changes" option)
				activePage.value.draft_blocks = pageData
			})
			.catch(handlePageWriteConflict)
			.finally(() => {
				if (activePage.value?.name === savedPage) savingPage.value = false
			})
	}

	function syncPageModified(response: any) {
		const modified = response?.docs?.[0]?.modified ?? response?.modified ?? response?.message
		if (activePage.value && modified) activePage.value.modified = modified
	}

	async function refreshActivePageModified() {
		const pageName = activePage.value?.name
		if (!pageName) return
		const page = await call("frappe.client.get_value", {
			doctype: "Studio Page",
			filters: pageName,
			fieldname: "modified",
		})
		if (activePage.value?.name === pageName) syncPageModified(page)
	}

	function handlePageWriteConflict(error: any) {
		if (error?.exc_type === "TimestampMismatchError") {
			if (pageConflict.value) return
			pageConflict.value = true
			showPageOptions.value = false
			dialog.confirm({
				title: "Page changed outside the editor",
				message:
					"This page was updated after you opened it. Refresh to load the latest version - your unsaved canvas changes will be replaced.",
				confirmLabel: "Refresh",
				theme: "amber",
				onConfirm: () => selectedPage.value && setPage(selectedPage.value),
			})
		} else throw error
	}

	// resolves to false when the page changed elsewhere: the conflict prompt takes it from there
	function updateActivePage(key: string, value: string | number): Promise<boolean> | undefined {
		return saveActivePage({ [key]: value } as PageFields)
	}

	function saveActivePage(values: PageFields): Promise<boolean> | undefined {
		if (!activePage.value) return
		const page = activePage.value
		return savePageFields(page, values)
			.then((response: any) => {
				if (activePage.value?.name !== page.name) return true
				Object.assign(activePage.value, values)
				syncPageModified(response)
				return true
			})
			.catch((error: any) => {
				handlePageWriteConflict(error)
				return false
			})
	}

	// saves the fields together, and rejects when the page changed after it was loaded instead of
	// overwriting the newer version
	async function updatePage(page: StudioPage, values: PageFields) {
		if (activePage.value?.name === page.name) {
			if (!(await saveActivePage(values))) throw new Error(PAGE_CHANGED_MESSAGE)
		} else {
			await savePageFields(page, values).catch(async (error: any) => {
				await studioPages.reload()
				throw error
			})
		}
		await studioPages.reload()
	}

	function savePageFields(page: StudioPage, values: PageFields) {
		return studioPages.runDocMethod.submit({
			name: page.name,
			method: "save_page_field",
			fieldname: values,
			known_modified: page.modified,
		})
	}

	// the open page's flag can be newer than its row in the pages list
	function pageAllowsGuests(page: StudioPage) {
		const isActive = activePage.value?.name === page.name
		return Boolean(isActive ? activePage.value?.allow_guest : page.allow_guest)
	}

	// A server tool (AI) wrote the page script straight to the DB / code file, so re-fetch the
	// page and re-run setup() on the canvas. (Standard pages update only after their app rebuilds.)
	async function reloadActivePageScript() {
		if (!activePage.value) return
		const page = await fetchPage(activePage.value.name)
		if (!page) return
		activePage.value = page
		await pageScope.loadPageScript(page)
	}

	async function publishPage() {
		// the publish button and the command palette both publish; one at a time
		if (!selectedPage.value || publishingPage.value) return
		publishingPage.value = true

		return studioPages.runDocMethod
			.submit(
				{
					name: selectedPage.value,
					method: "publish",
					known_modified: activePage.value?.modified,
				},
				{
					onError(error: any) {
						try {
							handlePageWriteConflict(error)
						} catch {
							toast.error("Failed to publish the page", {
								description: error.messages.join(", "),
								duration: Infinity,
								action: {
									label: "Edit Pages",
									onClick: () => {
										studioLayout.value.leftPanelActiveTab = "Pages"
									},
								},
							})
						}
					},
				},
			)
			.then(async (response: any) => {
				warnAboutUnresolvedVariants(response?.message?.unresolved_variants)
				const buildError = await generateAppBuild()
				activePage.value = await fetchPage(selectedPage.value!)
				if (!activeApp.value || !activePage.value) return
				if (buildError) {
					showBuildErrorDialog(
						buildError,
						"The page was published, but the app build failed - it may not reflect your latest changes.",
					)
				} else {
					openPageInBrowser(activeApp.value, activePage.value)
				}
			})
			.finally(() => (publishingPage.value = false))
	}

	async function unpublishPage() {
		if (!activePage.value) return
		const page = activePage.value
		const confirmed = await confirm(
			`Are you sure you want to unpublish the page "${page.page_title}"? It will no longer be publicly accessible.`,
		)
		if (!confirmed) {
			return
		}
		return studioPages.runDocMethod.submit(
			{
				name: page.name,
				method: "unpublish",
			},
			{
				onSuccess(data: any) {
					if (activePage.value?.name === page.name) {
						activePage.value.published = 0
						syncPageModified(data)
					}
					if (appPages.value[page.name]) appPages.value[page.name].published = 0
					toast.success("Page unpublished")
				},
				onError(error: any) {
					toast.error("Failed to unpublish the page", {
						description: error.messages.join(", "),
					})
				},
			},
		)
	}

	function revertPage() {
		if (!activePage.value) return
		dialog.confirm({
			title: "Revert changes",
			message:
				"This will discard all changes made to the page since it was last published. Are you sure you want to continue?",
			confirmLabel: "Revert",
			theme: "amber",
			onConfirm: async () => {
				try {
					await studioPages.runDocMethod.submit({
						name: selectedPage.value,
						method: "revert",
						known_modified: activePage.value?.modified,
					})
					await setPage(selectedPage.value!)
					toast.success("Changes reverted")
				} catch (error: any) {
					try {
						handlePageWriteConflict(error)
					} catch {
						toast.error("Failed to revert the changes", {
							description: error?.messages?.join(", "),
						})
					}
				}
			},
		})
	}

	function warnAboutUnresolvedVariants(names: string[] | undefined) {
		if (!names?.length) return
		toast.warning("Published with unresolved variants", {
			description: `${names.join(", ")} — open the page and use Keep to settle on one option.`,
		})
	}

	async function publishApp() {
		// the publish button and the command palette both publish; one at a time
		if (!activeApp.value || publishingApp.value) return
		publishingApp.value = true
		return studioApps.runDocMethod.submit(
			{
				name: activeApp.value.name,
				method: "publish_app",
			},
			{
				async onSuccess(data: any) {
					activePage.value = await fetchPage(selectedPage.value!)
					setAppPages(activeApp.value!.name)
					warnAboutUnresolvedVariants(data?.message?.unresolved_variants)
					const buildError = data?.message?.build_error
					if (buildError) {
						showBuildErrorDialog(
							buildError,
							"The app was published, but the build failed - published pages may not reflect your latest changes.",
						)
					} else {
						openPageInBrowser(activeApp.value!, activePage.value!)
						toast.success(`App published (${data?.message?.published_pages} pages)`)
					}
				},
				onError(error: any) {
					toast.error("Failed to publish the app", {
						description: error?.messages?.join(", "),
					})
				},
			},
		)
		.finally(() => (publishingApp.value = false))
	}

	async function unpublishApp() {
		if (!activeApp.value) return
		const confirmed = await confirm(
			`Are you sure you want to unpublish the app "${activeApp.value.app_name}"? It will no longer be publicly accessible.`,
		)
		if (!confirmed) {
			return
		}
		return studioApps.runDocMethod.submit(
			{
				name: activeApp.value.name,
				method: "unpublish_app",
			},
			{
				onSuccess() {
					setAppPages(activeApp.value!.name)
					toast.success("App unpublished")
				},
				onError(error: any) {
					toast.error("Failed to unpublish the app", {
						description: error?.messages?.join(", "),
					})
				},
			},
		)
	}

	let previewTab: Window | null = null
	function openPageInBrowser(app: StudioApp, page: StudioPage, preview: boolean = false) {
		let route = `/${app.route}${resolveRouteVariables(page.route)}`
		if (preview) {
			route = `/dev${route}`
		}
		if (import.meta.env.DEV) {
			route = `${window.site_url}${route}`
		}

		// a fresh tab opens in front; navigating a reused named tab leaves it in the background
		const nextTab = window.open(route, "_blank")
		if (nextTab) {
			previewTab?.close()
			previewTab = nextTab
		}
	}

	// substitute test route variables set by the user into the dynamic route so preview opens the concrete URL,
	// e.g. "/notes/:id" + { id: "note-1" } -> "/notes/note-1" (unset params keep their placeholder)
	function resolveRouteVariables(route: string) {
		return getRouteVariables(route).reduce((resolved, name) => {
			const value = routeVariables.value[name]
			return value ? resolved.replace(`:${name}`, encodeURIComponent(value)) : resolved
		}, route)
	}

	// Only a repository app ships .vue components. An empty app name clears the ones the last app registered.
	async function setCustomComponents() {
		const frappeApp = isDbApp.value ? "" : activeApp.value!.frappe_app!
		customVueComponents.value = await reloadCustomVueComponents(
			frappeApp,
			activeApp.value?.name ?? "",
			registeredComponents,
		)
		await registerCustomComponentPaths(customVueComponents.value)
	}

	// Reload source, components and the active page script after file changes.
	// Debounce to combine a local save and its realtime event into one refresh.
	const refreshAppFiles = useDebounceFn(async () => {
		if (!isDbApp.value) return
		await reloadAppRuntime()
		await useComponentStore().reloadComponentScripts()
		if (activePage.value) await pageScope.loadPageScript(activePage.value)
	}, 300)

	// Register the page and component script files of an exported app so the editor can load them.
	// Components cached from another app then load their scripts from this app.
	async function registerAppScripts() {
		unregisterStudioPageScripts()
		unregisterStudioComponentScripts()
		if (activeApp.value?.is_standard) {
			await registerStudioPageScripts(activeApp.value.frappe_app!)
			await registerStudioComponentScripts(activeApp.value.frappe_app!, activeApp.value.name)
		}
		await useComponentStore().reloadComponentScripts()
	}

	// build
	async function generateAppBuild(): Promise<{ error_log: string } | null> {
		if (!activeApp.value) return null
		try {
			const data: any = await studioApps.runDocMethod.submit({
				name: activeApp.value.name,
				method: "generate_app_build",
			})
			const buildError = data?.message?.build_error
			if (!buildError) {
				toast.success("App build generated")
			}
			return buildError ?? null
		} catch (error: any) {
			toast.warning("Skipped app build due to errors", {
				description: error?.messages?.join(", "),
				duration: Infinity,
			})
			return null
		}
	}

	function showBuildErrorDialog(buildError: { error_log: string }, message: string) {
		dialog.confirm({
			title: "App build failed",
			message: `${message} Check the error log for the full build output.`,
			theme: "amber",
			actions: [
				{
					label: "View Page",
					variant: "outline",
					onClick: () => {
						if (activeApp.value && activePage.value) {
							openPageInBrowser(activeApp.value, activePage.value)
						}
					},
				},
				{
					label: "View Error Log",
					variant: "solid",
					onClick: () => {
						window.open(`/app/error-log/${buildError.error_log}`, "_blank")
					},
				},
			],
		})
	}

	// styles
	const propertyFilter = ref<string | null>(null)

	// data
	const { router: appRouter, goToPage } = createEditorAppRouter()
	const routeObject = computed(() => {
		if (!activePage.value) return ""

		// Copy the route before applying test parameters, so the router's current route stays intact.
		const newRoute = { ...toRaw(appRouter.currentRoute.value) }
		// Seed each dynamic param with its design-time test value (empty string when unset),
		// e.g. "/hr/:employee/:id" -> { employee, id } filled from routeVariables
		const paramNames = getRouteVariables(activePage.value.route)
		newRoute.params = paramNames.reduce(
			(params, name) => {
				params[name] = routeVariables.value[name] ?? ""
				return params
			},
			{} as Record<string, string>,
		)

		return newRoute
	})

	// route variables on the active page that have no test value yet — used to nudge the user, since
	// unset variables render the page's empty state (no doc / no rows) which can look like a bug
	const areRouteVariablesSet = computed(() => {
		if (!activePage.value) return true
		return getRouteVariables(activePage.value.route).every((name) => !!routeVariables.value[name])
	})

	function loadRouteVariables(page: StudioPage) {
		const key = `${page.name}:routeVariables`
		try {
			const stored = localStorage.getItem(key)
			const parsed = stored ? JSON.parse(stored) : null
			routeVariables.value = parsed && typeof parsed === "object" && !Array.isArray(parsed) ? parsed : {}
		} catch (error) {
			console.error(`Failed to parse route variables for ${page.name}, resetting`, error)
			routeVariables.value = {}
			localStorage.removeItem(key)
		}
	}

	function setRouteVariable(name: string, value: string) {
		if (!activePage.value) return
		routeVariables.value[name] = value
		localStorage.setItem(`${activePage.value.name}:routeVariables`, JSON.stringify(routeVariables.value))
		resetState()
	}

	const resetState = useDebounceFn(async () => {
		const page = activePage.value
		if (!page) return
		// re-resolve data sources with the new value, then re-run the page script so bindings that
		// derive from a resource (e.g. refs seeded from note.doc via a watcher) re-bind to the new doc.
		await pageScope.setPageResources(page, true)
		await pageScope.loadPageScript(page)
	}, 300)

	const codeStore = useCodeStore()
	const pageScope = usePageScope()
	watch(
		() => activeApp.value?.data_source_version,
		(version) => {
			codeStore.usesDataSourceV2 = version === "v2"
			if (activePage.value) resetState()
		},
		// sync: the value must be set before the app's first page loads its data sources
		{ immediate: true, flush: "sync" },
	)
	codeStore.setRouteObject(routeObject)
	// Keep currentRoute as a ref so scripts can use router.currentRoute.value.
	// A deep readonly proxy would unwrap it.
	codeStore.setRouterObject(shallowReadonly(appRouter))
	// Watch routing inputs only. Canvas edits must not reset navigation made by the page script.
	const appRouteInputs = computed(() =>
		JSON.stringify([
			activePage.value?.name,
			activePage.value?.route,
			routeVariables.value,
			Object.values(appPages.value).map((page) => [page.route, page.page_title]),
		]),
	)
	watch(
		appRouteInputs,
		() =>
			activePage.value && goToPage(Object.values(appPages.value), activePage.value, routeVariables.value),
		{ immediate: true, flush: "sync" },
	)

	// A page script (or a composable/util it imports) hot-updated. Re-run it in place when it's the
	// active page so new refs/functions and changed dependency code show up on the canvas, in the
	// value selectors and in completions — no reload. Non-active pages refresh lazily on navigation
	// (studioPageScripts caches the latest setup).
	async function setPageData(page: StudioPage) {
		await pageScope.setPageVariables(page)
		await pageScope.setPageResources(page, true)
	}

	const variableConfigs = computed<Record<string, Variable>>(() => {
		const configs: Record<string, Variable> = {}
		studioVariables.data.map((variable: Variable) => {
			configs[variable.variable_name] = {
				...variable,
				initial_value: getInitialVariableValue(variable),
			}
		})
		return configs
	})

	const variableOptions = computed(() => {
		const options: VariableOption[] = []

		function traverse(obj: any, path = "") {
			for (const key in obj) {
				const currentPath = path ? `${path}.${key}` : key
				const variableType = path === "" ? variableConfigs.value[key]?.variable_type : typeof obj[key]
				options.push({
					value: currentPath,
					label: currentPath,
					type: variableType,
				})

				if (typeof obj[key] === "object" && obj[key] !== null) {
					// add nested properties
					traverse(obj[key], currentPath)
				}
			}
		}

		traverse(pageScope.variables)
		return options
	})

	const pageScriptBindingOptions = computed<VariableOption[]>(() => {
		return Object.entries(pageScope.pageScriptTemplateBindings).map(([key, value]) => ({
			value: key,
			label: key,
			type: typeof value,
		}))
	})

	return {
		// layout
		studioLayout,
		focusRightPanelFor,
		isDark,
		toggleTheme,
		isCanvasDark,
		mode,
		componentContextMenu,
		activeLayers,
		// dialogs
		showSearchBlock,
		showSettingsDialog,
		settingsTab,
		openSettings,
		showShortcutsDialog,
		showPageOptions,
		// studio app
		activeApp,
		isDbApp,
		refreshAppFiles,
		setApp,
		deleteApp,
		updateActiveApp,
		deleteAppPage,
		duplicateAppPage,
		pastePage,
		appPages,
		setAppPages,
		getAppPageRoute,
		// custom components
		setCustomComponents,
		customVueComponents,
		// cross-panel navigation
		selectedVueFile,
		selectedComponentScript,
		navigateToComponentScript,
		registerAppScripts,
		selectedVueComponent,
		navigateToCodeFile,
		navigateToVueComponent,
		showRouterEditor,
		// studio pages
		pageBlocks,
		selectedPage,
		settingPage,
		savingPage,
		publishingPage,
		publishingApp,
		pageConflict,
		activePage,
		setPage,
		savePage,
		updateActivePage,
		updatePage,
		pageAllowsGuests,
		syncPageModified,
		refreshActivePageModified,
		reloadActivePageScript,
		publishPage,
		unpublishPage,
		revertPage,
		publishApp,
		unpublishApp,
		openPageInBrowser,
		routeObject,
		routeVariables,
		areRouteVariablesSet,
		setRouteVariable,
		// app build
		generateAppBuild,
		// styles
		propertyFilter,
		// data/code
		variableConfigs,
		setPageData,
		variableOptions,
		pageScriptBindingOptions,
	}
})

export default useStudioStore
