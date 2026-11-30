import components from "@/data/components"
import { componentFolders } from "@/utils/components"
import { reactive } from "vue"
import type { CustomVueComponentMeta } from "@/runtime/types/vue"
import { parseSlotsFromTemplate } from "@/utils/slotParser.js"

type Slot = { name: string; type: "named" | "default" }

// "?slots" gives the slots of each file, read at build time by vite/componentSlots.js
const frappeUISlots: Record<string, Slot[]> = import.meta.glob(
	[
		"../../node_modules/frappe-ui/src/components/**/*.vue",
		"../../node_modules/frappe-ui/src/molecules/**/*.vue",
		"../../node_modules/frappe-ui/experimental/**/*.vue",
		"../../node_modules/frappe-ui/src/charts/*.vue",
		"!**/experimental/Charts/**",
		"!**/*.story.vue",
		"!**/stories/**",
	],
	{ query: "?slots", eager: true, import: "default" },
)

const studioSlots: Record<string, Slot[]> = import.meta.glob("@/runtime/components/core/*/*.vue", {
	query: "?slots",
	eager: true,
	import: "default",
})

// @framework/ui components (apps/frappe/ui)
const frameworkUISlots: Record<string, Slot[]> = import.meta.glob(
	["../../../../ui/src/components/**/*.vue", "!**/*.story.vue"],
	{ query: "?slots", eager: true, import: "default" },
)

// Component name -> "<Folder>/<File>.vue" under apps/frappe/ui/src/components.
// The folder often differs from the component name (Notifications, ActivityTimeline,
// ListView, FileUpload group several components each).
const frameworkUIComponentPaths: Record<string, string> = {
	FormLayout: "FormLayout/FormLayout.vue",
	Link: "Link/Link.vue",
	Grid: "Grid/Grid.vue",
	Phone: "Phone/Phone.vue",
	TableMultiSelect: "TableMultiSelect/TableMultiSelect.vue",
	NotificationPanel: "Notifications/NotificationPanel.vue",
	NotificationItem: "Notifications/NotificationItem.vue",
	ActivityTimeline: "ActivityTimeline/ActivityTimeline.vue",
	EmailItem: "ActivityTimeline/EmailItem.vue",
	CommentItem: "ActivityTimeline/CommentItem.vue",
	EmailComposer: "Composer/EmailComposer/EmailComposer.vue",
	CommentComposer: "Composer/CommentComposer/CommentComposer.vue",
	Filter: "Filter/Filter.vue",
	SortBy: "SortBy/SortBy.vue",
	QuickFilter: "QuickFilter/QuickFilter.vue",
	ColumnSettings: "ColumnSettings/ColumnSettings.vue",
	ListViewShell: "ListView/ListViewShell.vue",
	FileUploadDialog: "FileUpload/FileUploadDialog.vue",
	AttachmentsList: "FileUpload/AttachmentsList.vue",
	UploadTray: "FileUpload/UploadTray.vue",
}

const customComponentFilePaths = new Map<string, string>()

async function registerCustomComponentPaths(components: CustomVueComponentMeta[]) {
	const previousPaths = new Map(customComponentFilePaths)
	customComponentFilePaths.clear()
	for (const comp of components) {
		customComponentFilePaths.set(comp.component_name, comp.file_path)
	}
	for (const [name, filePath] of previousPaths) {
		if (customComponentFilePaths.get(name) !== filePath) invalidateComponentCache(name)
	}
	await Promise.all(components.map((comp) => getComponentSlots(comp.component_name, true)))
}

const slotsCache = reactive(new Map<string, Slot[]>())

async function getComponentSlots(componentName: string, isCustomVueComponent?: boolean) {
	if (isCustomVueComponent && !slotsCache.has(componentName)) {
		const slots = await fetchCustomComponentSlots(componentName)
		if (slots) slotsCache.set(componentName, slots)
	}
	return getCachedSlots(componentName)
}

function componentHasDefaultSlot(componentName: string): boolean {
	return getCachedSlots(componentName).some((slot) => slot.type === "default")
}

function getCachedSlots(componentName: string): Slot[] {
	if (!slotsCache.has(componentName)) {
		const slots = getLibraryComponentSlots(componentName)
		if (slots) slotsCache.set(componentName, slots)
	}
	return slotsCache.get(componentName) ?? []
}

function invalidateComponentCache(componentName: string) {
	slotsCache.delete(componentName)
}

function getLibraryComponentSlots(componentName: string): Slot[] | undefined {
	if (components.isFrappeUIComponent(componentName)) return getFrappeUISlots(componentName)
	if (components.isFrameworkUIComponent(componentName)) {
		const relativePath = frameworkUIComponentPaths[componentName]
		return frameworkUISlots[`../../../../ui/src/components/${relativePath}`]
	}
	return studioSlots[`/src/runtime/components/core/${componentName}/${componentName}.vue`]
}

// Tries the flat components path, then a component folder, then a filename scan across the
// glob. The scan covers cases where the file name doesn't drive the path: molecules under
// molecules/<family>/ (List family) and grouped families whose parts share one
// folder (SettingsDialog/SettingsRow.vue, …).
function getFrappeUISlots(componentName: string): Slot[] | undefined {
	const base = "../../node_modules/frappe-ui/src"
	const folderName = componentFolders[componentName] || componentName
	const path = [
		`${base}/components/${componentName}.vue`,
		`${base}/components/${folderName}/${componentName}.vue`,
		Object.keys(frappeUISlots).find((path) => path.endsWith(`/${componentName}.vue`)),
	].find((path) => path && frappeUISlots[path])
	return path ? frappeUISlots[path] : undefined
}

async function fetchCustomComponentSlots(componentName: string): Promise<Slot[] | undefined> {
	const filePath = customComponentFilePaths.get(componentName)
	if (!filePath) return

	try {
		// Use Vite's ?raw import to get unprocessed file content as a string. In dev, a unique
		// query busts the browser's ES-module cache so a re-fetch after invalidateComponentCache
		// (HMR content edit) gets the new source instead of the stale cached module.
		const cacheBust = import.meta.env.DEV ? `&t=${Date.now()}` : ""
		const module = await import(/* @vite-ignore */ `${filePath}?raw${cacheBust}`)
		// the app changed while this file loaded, and the name now belongs to another file
		if (customComponentFilePaths.get(componentName) !== filePath) return
		return module.default ? parseSlotsFromTemplate(module.default) : undefined
	} catch (error) {
		console.error(`Error fetching custom component template ${componentName}:`, error)
	}
}

export { getComponentSlots, componentHasDefaultSlot, invalidateComponentCache, registerCustomComponentPaths }
