import assert from "node:assert/strict"
import { createRequire } from "node:module"
import test from "node:test"
import { fileURLToPath, pathToFileURL } from "node:url"
import vue from "@vitejs/plugin-vue"
import { build } from "vite"

const source = fileURLToPath(new URL("../../src/", import.meta.url))
const require = createRequire(import.meta.url)

async function loadRuntime() {
	const vueUrl = JSON.stringify(pathToFileURL(require.resolve("vue")).href)
	const modules = {
		vue: `
			export * from ${vueUrl}
			import { createRenderer } from ${vueUrl}
			export const { createApp } = createRenderer({
				createElement: () => ({}), createText: () => ({}), createComment: () => ({}),
				setText() {}, setElementText() {}, insert() {}, remove() {}, patchProp() {},
				parentNode: () => null, nextSibling: () => null,
			})`,
		"@/runtime/AppRenderer.vue": `
			import { inject } from "vue"
			export default { setup() { inject("reportTitle")("Board"); return () => null } }`,
	}
	const result = await build({
		configFile: false,
		logLevel: "silent",
		plugins: [
			vue(),
			{
				name: "studio-island-test",
				enforce: "pre",
				resolveId(id) {
					if (id in modules || id === "test-entry") return `\0${id}`
					if (id === "vue-router") return { id: pathToFileURL(require.resolve(id)).href, external: true }
					if (id === pathToFileURL(require.resolve("vue")).href) return { id, external: true }
					if (id === "@/runtime/utils/islandRoute") return `${source}runtime/utils/islandRoute.ts`
				},
				load: (id) =>
					id === "\0test-entry"
						? `export { default as StudioIsland } from ${JSON.stringify(`${source}runtime/StudioIsland.vue`)}
							export { islandPath } from "@/runtime/utils/islandRoute"
							export { createApp, h, shallowRef } from "vue"`
						: modules[id.slice(1)],
			},
		],
		build: {
			write: false,
			minify: false,
			rolldownOptions: { input: "test-entry", preserveEntrySignatures: "strict" },
		},
	})
	const runtime = await import(
		`data:text/javascript;base64,${Buffer.from(result.output[0].code).toString("base64")}`
	)
	const router = await import(pathToFileURL(require.resolve("vue-router")).href)
	return { ...runtime, ...router }
}

async function mountIsland(runtime, initialProps) {
	const island = createIsland(runtime, initialProps)
	await island.start()
	return island
}

function createIsland(runtime, initialProps) {
	const history = runtime.createMemoryHistory()
	history.replace(runtime.islandPath(initialProps))
	const router = runtime.createRouter({
		history,
		routes: [
			{ path: "/", redirect: "/board" },
			{ path: "/:page", component: { render: () => null } },
		],
	})
	const events = { title: [], route: [] }
	const props = runtime.shallowRef({
		...initialProps,
		onTitle: (title) => events.title.push(title),
		onRoute: (route, query) => events.route.push([route, query]),
	})
	const app = runtime.createApp({ render: () => runtime.h(runtime.StudioIsland, props.value) })
	app.use(router)
	app.mount({})
	const start = () => router.push(history.location)
	const update = async (next) => {
		props.value = { ...props.value, ...next }
		await new Promise((resolve) => setTimeout(resolve))
	}
	return { app, router, events, start, update }
}

test("islandPath joins the route below the page and its query", async () => {
	const { islandPath } = await loadRuntime()
	assert.equal(islandPath({}), "/")
	assert.equal(islandPath({ route: ["orders"], query: { status: "Draft" } }), "/orders?status=Draft")
})

test("the island reports its title and its own navigation, never its first route", async () => {
	const runtime = await loadRuntime()
	const { router, events, app } = await mountIsland(runtime, { route: [], query: {} })

	assert.equal(router.currentRoute.value.path, "/board")
	assert.deepEqual(events.title, ["Board"])
	assert.deepEqual(events.route, [])

	await router.push("/customers?tab=open")
	assert.deepEqual(events.route, [[["customers"], { tab: "open" }]])

	app.unmount()
	await router.push("/board")
	assert.equal(events.route.length, 1)
})

test("the island starts at the route it is given and follows route updates", async () => {
	const runtime = await loadRuntime()
	const { router, app, update } = await mountIsland(runtime, { route: ["customers"], query: {} })
	assert.equal(router.currentRoute.value.path, "/customers")

	await update({ route: ["board"], query: { range: "week" } })
	assert.equal(router.currentRoute.value.fullPath, "/board?range=week")
	app.unmount()
})

test("a route the host sets is not reported back, even through a redirect", async () => {
	const runtime = await loadRuntime()
	const { router, events, app, update } = await mountIsland(runtime, { route: ["customers"], query: {} })

	await update({ route: ["orders"], query: { status: "Draft" } })
	assert.equal(router.currentRoute.value.fullPath, "/orders?status=Draft")
	await update({ route: [], query: {} })
	assert.equal(router.currentRoute.value.path, "/board")
	assert.deepEqual(events.route, [])

	await router.push("/customers")
	assert.deepEqual(events.route, [[["customers"], {}]])
	app.unmount()
})

test("the host can return home while the island's first page is loading", async () => {
	const runtime = await loadRuntime()
	const { app, router, events, start, update } = createIsland(runtime, { route: ["customers"] })
	router.beforeResolve(async (to) => {
		if (to.path === "/customers") await update({ route: [] })
	})

	await start()

	assert.equal(router.currentRoute.value.path, "/board")
	assert.deepEqual(events.route, [])
	app.unmount()
})

test("the app's navigation is reported when it overtakes the first page", async () => {
	const runtime = await loadRuntime()
	const { app, router, events, start } = createIsland(runtime, { route: ["customers"] })
	router.beforeResolve(async (to) => {
		if (to.path === "/customers") await router.push("/orders")
	})

	await start()

	assert.equal(router.currentRoute.value.path, "/orders")
	assert.deepEqual(events.route, [[["orders"], {}]])
	app.unmount()
})

test("a host that returns before its last route loads keeps the page it returned to", async () => {
	const runtime = await loadRuntime()
	const { router, events, app, update } = await mountIsland(runtime, { route: ["board"], query: {} })
	let finishLoading
	const loading = new Promise((resolve) => (finishLoading = resolve))
	router.beforeEach((to) => (to.path === "/customers" ? loading : undefined))

	await update({ route: ["customers"] })
	await update({ route: ["board"] })
	finishLoading()
	await new Promise((resolve) => setTimeout(resolve))

	assert.equal(router.currentRoute.value.path, "/board")
	assert.deepEqual(events.route, [])

	await router.push("/orders")
	assert.deepEqual(events.route, [[["orders"], {}]])
	app.unmount()
})

test("a host that echoes the island's route does not cancel the island's next navigation", async () => {
	const runtime = await loadRuntime()
	const { router, events, app, update } = await mountIsland(runtime, { route: ["board"], query: {} })
	await router.push("/orders")
	let finishLoading
	const loading = new Promise((resolve) => (finishLoading = resolve))
	router.beforeEach((to) => (to.path === "/customers" ? loading : undefined))

	const navigation = router.push("/customers")
	await update({ route: ["orders"] })
	finishLoading()
	await navigation

	assert.equal(router.currentRoute.value.path, "/customers")
	assert.deepEqual(events.route.at(-1), [["customers"], {}])
	app.unmount()
})

test("an encoded segment, repeated query and flag survive a host route round-trip", async () => {
	const runtime = await loadRuntime()
	const { router, events, app, update } = await mountIsland(runtime, { route: ["board"] })
	await router.push("/orders/a%2Fb?tag=a&tag=b&flag")
	const [route, query] = events.route.at(-1)
	assert.deepEqual(route, ["orders", "a/b"])
	assert.deepEqual(query, { tag: ["a", "b"], flag: null })
	await update({ route, query })
	assert.equal(router.currentRoute.value.fullPath, "/orders/a%2Fb?tag=a&tag=b&flag")
	app.unmount()
})

test("the island's navigation is reported when it overtakes a loading host route", async () => {
	const runtime = await loadRuntime()
	const { router, events, app, update } = await mountIsland(runtime, { route: ["board"], query: {} })
	let finishLoading
	const loading = new Promise((resolve) => (finishLoading = resolve))
	router.beforeEach((to) => (to.path === "/customers" ? loading : undefined))

	await update({ route: ["customers"] })
	await router.push("/orders")
	finishLoading()
	await new Promise((resolve) => setTimeout(resolve))

	assert.equal(router.currentRoute.value.path, "/orders")
	assert.deepEqual(events.route, [[["orders"], {}]])
	app.unmount()
})

test("a host echo of a hash or an unescaped segment does not navigate", async () => {
	const runtime = await loadRuntime()
	const { router, events, app, update } = await mountIsland(runtime, { route: ["board"], query: {} })
	await router.push("/a@b.com?email=a@b.com#notes")
	const [route, query] = events.route.at(-1)
	let navigations = 0
	router.beforeEach(() => void navigations++)

	await update({ route, query })

	assert.equal(navigations, 0)
	assert.equal(router.currentRoute.value.fullPath, "/a@b.com?email=a@b.com#notes")
	app.unmount()
})
