import components from "@/data/components"
import { reactive } from "vue"
import type { CustomVueComponentMeta } from "@/runtime/types/vue"

// "?slots" gives the slot names of each file, read at build time by vite/componentSlots.js
const frappeUISlots = indexByFileName(
	import.meta.glob(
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
	),
)

const studioSlots = indexByFileName(
	import.meta.glob("@/runtime/components/core/*/*.vue", { query: "?slots", eager: true, import: "default" }),
)

// @framework/ui components (apps/frappe/ui)
const frameworkUISlots = indexByFileName(
	import.meta.glob(["../../../../ui/src/components/**/*.vue", "!**/*.story.vue"], {
		query: "?slots",
		eager: true,
		import: "default",
	}),
)

// A component's file has its name, but its folder often has another (Notifications, ListView).
// frappe-ui has some file names in two folders: src/components wins, then the first path.
function indexByFileName(slotsByPath: Record<string, unknown>) {
	const index: Record<string, string[]> = {}
	for (const [path, slots] of Object.entries(slotsByPath)) {
		const name = path.split("/").pop()!.replace(".vue", "")
		if (!index[name] || path.includes("frappe-ui/src/components/")) index[name] = slots as string[]
	}
	return index
}

const customComponentFilePaths = new Map<string, string>()

async function registerCustomComponentPaths(components: CustomVueComponentMeta[]) {
	const previousPaths = new Map(customComponentFilePaths)
	customComponentFilePaths.clear()
	for (const comp of components) {
		customComponentFilePaths.set(comp.component_name, comp.file_path)
	}
	for (const [name, filePath] of previousPaths) {
		if (customComponentFilePaths.get(name) !== filePath) customComponentSlots.delete(name)
	}
	await Promise.all(components.map((comp) => getComponentSlots(comp.component_name, true)))
}

// reactive, so the canvas follows when the slots of a custom component load or change
const customComponentSlots = reactive(new Map<string, string[]>())

async function getComponentSlots(componentName: string, isCustomVueComponent?: boolean) {
	if (isCustomVueComponent && !customComponentSlots.has(componentName)) {
		const slots = await fetchCustomComponentSlots(componentName)
		if (slots) customComponentSlots.set(componentName, slots)
	}
	return findSlots(componentName)
}

function componentHasDefaultSlot(componentName: string): boolean {
	return findSlots(componentName).includes("default")
}

function setCustomComponentSlots(filePath: string, slots: string[]) {
	for (const [name, path] of customComponentFilePaths) {
		if (path === filePath) customComponentSlots.set(name, slots)
	}
}

function findSlots(componentName: string): string[] {
	const custom = customComponentSlots.get(componentName)
	if (custom) return custom
	if (components.isFrappeUIComponent(componentName)) return frappeUISlots[componentName] ?? []
	if (components.isFrameworkUIComponent(componentName)) return frameworkUISlots[componentName] ?? []
	return studioSlots[componentName] ?? []
}

async function fetchCustomComponentSlots(componentName: string): Promise<string[] | undefined> {
	const filePath = customComponentFilePaths.get(componentName)
	if (!filePath) return

	try {
		// A new query each time gets past the browser's module cache, so a fetch after the file
		// changed gives the new slots.
		const module = await import(/* @vite-ignore */ `${filePath}?slots&t=${Date.now()}`)
		// the app changed while this file loaded, and the name now belongs to another file
		if (customComponentFilePaths.get(componentName) !== filePath) return
		return module.default
	} catch (error) {
		console.error(`Error fetching custom component slots ${componentName}:`, error)
	}
}

export { getComponentSlots, componentHasDefaultSlot, setCustomComponentSlots, registerCustomComponentPaths }
