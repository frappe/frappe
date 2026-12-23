import assert from "node:assert/strict"
import { existsSync } from "node:fs"
import { createRequire } from "node:module"
import test from "node:test"
import { fileURLToPath, pathToFileURL } from "node:url"
import { build } from "vite"

const source = fileURLToPath(new URL("../../src/", import.meta.url))
const require = createRequire(import.meta.url)
const vue = pathToFileURL(require.resolve("vue")).href

const modules = {
	"test-entry": `
		export * from "test-state"
		export { mountIsland } from "@/runtime/mountIsland"
		export * from "@/runtime/utils/variants"
		export { loadPage, useLoadedPage } from "@/runtime/pages/pageLoader"
		export { default as Block } from "@/runtime/utils/block"
		export { default as useCodeStore } from "@/runtime/stores/codeStore"
		export { default as useComponentStore } from "@/runtime/stores/componentStore"
		export { listeners as pageListeners, setPageScriptImporters } from "@/runtime/data/studioPageScripts"
		export {
			listeners as componentListeners, setComponentScriptImporters,
		} from "@/runtime/data/studioComponentScripts"
		export { routerKey } from "vue-router"
		export { nextTick } from "vue"`,
	"test-state":
		"export const boots = []; export const routers = []; export const pages = []; export const components = []",
	vue: `
		export * from "${vue}"
		import { createRenderer } from "${vue}"
		export const { createApp } = createRenderer({ createComment: () => ({}), insert() {}, remove() {} })`,
	"frappe-ui": `
		import { boots, pages, components } from "test-state"
		export const frappeRequest = async () => ({ boot: await boots.shift() })
		export const createResource = ({ params }) => ({
			fetch() {
				return new Promise((resolve) => pages.push({ params, respond: (data) => resolve((this.data = data)) }))
			},
		})
		export const call = () => new Promise((resolve) => components.push(resolve))
		export const resourcesPlugin = { install() {} }
		export const createDocumentResource = () => ({})
		export const createListResource = () => ({})
		export const useCall = () => ({})
		export const useList = () => ({})
		export const useDoc = () => ({})
		export const dialog = {}
		export const toast = {}`,
	"@framework/ui/island": `
		import { createApp } from "vue"
		export async function mountVueIsland(el, { configure }) {
			const app = createApp({ render: () => null })
			configure(app)
			app.mount(el)
			return { update() {}, unmount: () => app.unmount() }
		}`,
	"@/runtime/router/app_router": `
		import { routers } from "test-state"
		export async function createAppRouter() {
			routers.push({ currentRoute: { value: { fullPath: "/board" } } })
			return routers.at(-1)
		}`,
	"@/runtime/browserRuntime/appRuntime":
		"export const compileComponentScript = () => null; export const compilePageScript = () => null",
	"@/runtime/socket": "export const initSocket = () => { throw new Error('an island opens no socket') }",
	"@/runtime/setupFrappeUIResource": "",
	"@/runtime/StudioIsland.vue": "export default {}",
	"@/runtime/AppRenderer.vue": "export default {}",
	"@/runtime/pages/ErrorPage.vue": "export default {}",
	dompurify: "export default {}",
}

async function loadRuntime() {
	const result = await build({
		configFile: false,
		logLevel: "silent",
		plugins: [
			{
				name: "mount-island-test",
				enforce: "pre",
				resolveId(id) {
					if (id in modules) return `\0${id}`
					if (id.startsWith("~icons/")) return "\0dompurify"
					if (id === vue) return { id, external: true }
					if (["pinia", "vue-router", "@vueuse/core", "acorn"].includes(id))
						return { id: pathToFileURL(require.resolve(id)).href, external: true }
					if (id.startsWith("@/"))
						return [".ts", ".js", "/index.ts"].map((end) => source + id.slice(2) + end).find(existsSync)
				},
				load: (id) => modules[id.slice(1)],
				transform(code, id) {
					if (/\/data\/studio(Component|Page)Scripts\.ts$/.test(id))
						return `${code}\nexport { hotUpdateListeners as listeners }`
				},
			},
		],
		build: {
			write: false,
			minify: false,
			rolldownOptions: { input: "test-entry", preserveEntrySignatures: "strict" },
		},
	})
	return import(`data:text/javascript;base64,${Buffer.from(result.output[0].code).toString("base64")}`)
}

const runtime = await loadRuntime()
globalThis.window = {}

async function mountIsland({ host, boot, button = {} } = {}) {
	let app
	runtime.boots.push(boot)
	const { unmount } = await runtime.mountIsland(
		{},
		{ host },
		{ appName: "shop", setup: (vueApp) => (app = vueApp.component("Button", button)) },
	)
	const router = runtime.routers.at(-1)
	app.provide(runtime.routerKey, router)
	const run = (fn) => app.runWithContext(fn)
	return {
		run,
		unmount,
		pinia: app.config.globalProperties.$pinia,
		loadPage(name) {
			const to = { fullPath: "/board", meta: { appName: "shop", pageName: name } }
			const loading = run(() => runtime.loadPage(router, to, { meta: {} }))
			const { params, respond } = runtime.pages.pop()
			const page = { name, blocks: "[{}]", variables: [], resources: [] }
			return { loading, params, respond: (data) => respond({ ...page, ...data }) }
		},
	}
}

function assertStoresAreGone({ pinia }) {
	assert.equal(pinia._s.size, 0)
	assert.deepEqual(pinia.state.value, {})
}

/** What a page loaded now can read of the values its mount was given. */
async function readFromPage(island) {
	const page = island.loadPage("board")
	page.respond()
	await page.loading
	const { scope } = island.run(runtime.useLoadedPage)
	const read = (value) => scope.evaluateDynamicValues(value)
	const values = { boot: read("{{ boot }}"), socket: read("{{ socket }}"), button: read("() => Button")() }
	scope.teardownPage()
	return values
}

test("a page gets the app's boot data and the host's socket, if there is one", async () => {
	const boot = { roles: ["Customer"] }
	const socket = { disconnect: () => assert.fail("the host owns the socket") }
	for (const host of [undefined, {}, { socket: null }, { socket }]) {
		const island = await mountIsland({ host, boot })
		const values = await readFromPage(island)
		assert.equal(values.boot, boot)
		assert.equal(values.socket, host?.socket ?? null)
		island.unmount()
	}
})

test("a mount keeps its own boot, socket and components while others come and go", async () => {
	const mine = { boot: { user: "first" }, socket: {}, button: {} }
	const first = await mountIsland({ ...mine, host: { socket: mine.socket } })
	const second = await mountIsland({ boot: { user: "second" } })
	assert.deepEqual((await readFromPage(second)).boot, { user: "second" })
	const assertUnchanged = async () => {
		const values = await readFromPage(first)
		for (const key of Object.keys(mine)) assert.equal(values[key], mine[key], key)
	}
	await assertUnchanged()
	second.unmount()
	await assertUnchanged()
	first.unmount()
})

test("a cancelled mount that lands late does not replace the values of the live one", async () => {
	const lateBoot = Promise.withResolvers()
	const cancelled = mountIsland({ boot: lateBoot.promise, host: { socket: {} } })
	const boot = { user: "live" }
	const live = await mountIsland({ boot })
	lateBoot.resolve({ user: "cancelled" })
	const { unmount } = await cancelled
	unmount()

	const values = await readFromPage(live)
	assert.equal(values.boot, boot)
	assert.equal(values.socket, null)
	live.unmount()
})

test("variant sets with one name show the URL's option in every mount", async () => {
	const mounts = [await mountIsland(), await mountIsland()]
	const sets = mounts.map((island, index) =>
		island.run(() => {
			const blockId = `block-${index}`
			runtime.retainVariantSet(blockId)
			return runtime.registerVariantSet({ blockId, name: "Theme", options: ["Light", "Dark"], optionIds: [] })
		}),
	)
	mounts.forEach((island, index) => {
		assert.equal(runtime.activeVariantIndex(sets[index], "theme.dark"), 1)
		const mounted = island.run(() => runtime.useMountedVariantSets()).value
		assert.deepEqual(
			mounted.map((set) => set.blockId),
			[`block-${index}`],
		)
		island.unmount()
	})
})

test("unmount disposes the island's stores and leaves another mount's alone", async () => {
	const kept = await mountIsland()
	const removed = await mountIsland()
	for (const island of [kept, removed]) {
		island.run(() => [runtime.useCodeStore(), runtime.useComponentStore()])
	}
	assert.equal(runtime.componentListeners.size, 2)
	assert.equal(runtime.pageListeners.size, 2)

	removed.unmount()
	assertStoresAreGone(removed)
	assert.equal(kept.pinia._s.size, 2)
	assert.equal(runtime.componentListeners.size, 1)
	assert.equal(runtime.pageListeners.size, 1)

	kept.unmount()
	assert.equal(runtime.componentListeners.size, 0)
	assert.equal(runtime.pageListeners.size, 0)
})

test("two mounts of an app each load their own page", async () => {
	const first = await mountIsland()
	const second = await mountIsland()
	const board = first.loadPage("board")
	const orders = second.loadPage("orders")
	assert.equal(board.params.app_name, "shop")

	orders.respond()
	await orders.loading
	board.respond()
	await board.loading

	assert.equal(first.run(runtime.useLoadedPage).page.name, "board")
	assert.equal(second.run(runtime.useLoadedPage).page.name, "orders")
	first.unmount()
	second.unmount()
})

test("unmount ignores a pending page without reviving the stores", async () => {
	const island = await mountIsland()
	const page = island.loadPage("board")
	island.unmount()
	page.respond({ components: [cardDoc] })
	await page.loading
	assertStoresAreGone(island)
})

const card = { componentName: "card", isStudioComponent: true }
const cardDoc = {
	component_id: "card",
	block: JSON.stringify({ componentName: "container", children: [card] }),
}

/** Unmounts a second copy of the app, which leaves Pinia pointing at the stores of that copy. */
async function mountAndUnmountAnother() {
	const other = await mountIsland()
	other.run(() => runtime.useComponentStore())
	other.unmount()
	return other
}

for (const pendingScript of ["page", "component"]) {
	test(`a pending ${pendingScript} script keeps its island after another is unmounted`, async (t) => {
		t.after(() => {
			runtime.setPageScriptImporters({})
			runtime.setComponentScriptImporters({})
		})
		const script = Promise.withResolvers()
		const started = Promise.withResolvers()
		const loadScript = () => {
			started.resolve()
			return script.promise
		}
		if (pendingScript === "page") runtime.setPageScriptImporters({ board: loadScript })
		else runtime.setComponentScriptImporters({ card: loadScript })

		const island = await mountIsland()
		const page = island.loadPage("board")
		const block = {
			componentName: "container",
			children: [card],
			componentSlots: { default: { slotName: "default", slotContent: [card] } },
		}
		page.respond({ blocks: JSON.stringify([block]), components: [cardDoc] })
		await started.promise
		const other = await mountAndUnmountAnother()
		script.resolve({ default: pendingScript === "page" ? () => ({}) : {} })
		await page.loading

		const { root } = island.run(runtime.useLoadedPage)
		assert.ok(root.children[0] instanceof runtime.Block)
		assert.ok(root.componentSlots.default.slotContent[0] instanceof runtime.Block)
		assert.ok(island.pinia._s.get("componentStore").componentMap.has("card"))
		assertStoresAreGone(other)
		island.unmount()
	})
}

test("a pending component keeps its island after another is unmounted", async () => {
	const island = await mountIsland()
	const store = island.run(() => runtime.useComponentStore())
	const loading = store.loadComponent("card")
	const other = await mountAndUnmountAnother()
	runtime.components.pop()(cardDoc)
	await loading

	assert.ok(store.componentMap.get("card").children[0] instanceof runtime.Block)
	assertStoresAreGone(other)
	island.unmount()
})

test("a default slot's deferred selection leaves other mounts' stores alone", async (t) => {
	t.after(() => runtime.Block.setComponents({}))
	const island = await mountIsland()
	const other = await mountAndUnmountAnother()
	runtime.Block.setComponents({ container: { initialSlots: ["default"] } })
	const block = island.run(() => new runtime.Block({ componentName: "container" }))
	await runtime.nextTick()
	assert.equal(block.componentSlots.default.slotName, "default")
	assertStoresAreGone(other)
	island.unmount()
})
