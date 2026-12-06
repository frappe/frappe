import assert from "node:assert/strict"
import fs from "node:fs"
import os from "node:os"
import path from "node:path"
import test from "node:test"
import componentSlots from "../componentSlots.js"

function withComponent(files, callback) {
	const folder = fs.mkdtempSync(path.join(os.tmpdir(), "studio-component-slots-"))
	try {
		for (const [name, content] of Object.entries(files)) fs.writeFileSync(path.join(folder, name), content)
		return callback(folder, componentSlots())
	} finally {
		fs.rmSync(folder, { recursive: true })
	}
}

function loadSlots(files) {
	return withComponent(files, (folder, plugin) => {
		const code = plugin.load(`\0slots:${path.join(folder, "Card.vue")}`)
		return JSON.parse(code.replace("export default ", ""))
	})
}

test("a component's slots are the ones in its template and the ones it declares", () => {
	const slots = loadSlots({
		"types.ts": `
			interface BaseSlots { label?: () => any }
			export interface CardSlots extends BaseSlots { default?: () => any; "item-prefix"?: (props: { item: string }) => any }
		`,
		"Card.vue": `
			<template>
				<!-- <slot name="removed" /> -->
				<header><slot name="header" /></header>
				<slot name="default" />
				<Inner><template v-for="name in names" #[name]><slot :name="name" /></template></Inner>
			</template>
			<script setup lang="ts">
			import type { CardSlots } from "./types"
			defineSlots<CardSlots>()
			const example = '<slot name="example" />'
			</script>
		`,
	})

	assert.deepEqual(slots, ["header", "default", "item-prefix", "label"])
})

test("a component with a render function gives the slots in its options", () => {
	const slots = loadSlots({
		"Card.vue": `
			<script lang="ts">
			import { defineComponent, h, type SlotsType } from "vue"
			export default defineComponent({
				slots: Object as SlotsType<{ prefix: void; default: void }>,
				setup: (props, { slots }) => () => h("div", [slots.prefix?.(), slots.default?.()]),
			})
			</script>
		`,
	})

	assert.deepEqual(slots, ["prefix", "default"])
})

test("names that are only known at run time do not hide the fixed names or the template's slots", () => {
	const slots = loadSlots({
		"Card.vue": `
			<template><slot name="footer" /></template>
			<script setup lang="ts">
			type Kind = { type: "email" } | { type: "comment" }
			defineSlots<{ [K in Kind as \`item-\${K["type"]}\`]?: () => any } & { load_more?: () => any }>()
			</script>
		`,
	})

	assert.deepEqual(slots, ["footer", "load_more"])
})

test("an edit to an imported slots type updates the component's slots", () => {
	const component = `
		<template><div /></template>
		<script setup lang="ts">
		import type { CardSlots } from "./types"
		defineSlots<CardSlots>()
		</script>
	`
	withComponent({ "Card.vue": component, "types.ts": "export interface CardSlots { header?: () => any }" }, (folder, plugin) => {
		const id = `\0slots:${path.join(folder, "Card.vue")}`
		const types = path.join(folder, "types.ts")
		const watched = []
		const invalidated = []
		const sent = []
		let importers = new Set(["componentSlots.ts"])
		const server = {
			watcher: { add: (files) => watched.push(...files) },
			moduleGraph: {
				getModuleById: (moduleId) => ({ id: moduleId, importers }),
				invalidateModule: (module) => invalidated.push(module.id),
			},
			ws: { send: (message) => sent.push(message.data) },
		}
		plugin.configureServer(server)
		plugin.load(id)
		assert.ok(watched.includes(types))

		const update = () => plugin.handleHotUpdate.handler({ file: types, modules: [], server })?.map((module) => module.id)
		assert.equal(update(), undefined)

		fs.writeFileSync(types, "export interface CardSlots { header?: () => any; footer?: () => any }")
		assert.deepEqual(update(), [id])
		assert.deepEqual(sent, [])

		// an app's own component is fetched at run time, so nothing imports its slots
		importers = new Set()
		fs.writeFileSync(types, "export interface CardSlots { header?: () => any }")
		assert.equal(update(), undefined)
		assert.deepEqual(invalidated, [id])
		assert.deepEqual(sent, [{ file: path.join(folder, "Card.vue"), slots: ["header"] }])

		// the type moves to another file with the same names, and then that file changes
		const moved = path.join(folder, "moved.ts")
		fs.writeFileSync(moved, fs.readFileSync(types, "utf-8"))
		fs.writeFileSync(path.join(folder, "Card.vue"), component.replace("./types", "./moved"))
		plugin.handleHotUpdate.handler({ file: path.join(folder, "Card.vue"), modules: [], server })
		assert.equal(sent.length, 1)
		fs.writeFileSync(moved, "export interface CardSlots { body?: () => any }")
		plugin.handleHotUpdate.handler({ file: moved, modules: [], server })
		assert.equal(sent.length, 2)
	})
})
