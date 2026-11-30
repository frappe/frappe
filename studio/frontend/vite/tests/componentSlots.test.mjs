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
		const code = plugin.load.call({ addWatchFile() {} }, `\0slots:${path.join(folder, "Card.vue")}`)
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
				<header><slot name="header" /></header>
				<slot />
				<Inner><template v-for="name in names" #[name]><slot :name="name" /></template></Inner>
			</template>
			<script setup lang="ts">
			import type { CardSlots } from "./types"
			defineSlots<CardSlots>()
			</script>
		`,
	})

	assert.deepEqual(slots, [
		{ name: "header", type: "named" },
		{ name: "default", type: "default" },
		{ name: "item-prefix", type: "named" },
		{ name: "label", type: "named" },
	])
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

	assert.deepEqual(slots, [
		{ name: "prefix", type: "named" },
		{ name: "default", type: "default" },
	])
})

test("a slots type with no fixed keys leaves the template's slots", () => {
	const slots = loadSlots({
		"Card.vue": `
			<template><slot name="footer" /></template>
			<script setup lang="ts">
			defineSlots<Record<string, () => any>>()
			</script>
		`,
	})

	assert.deepEqual(slots, [{ name: "footer", type: "named" }])
})

test("a slot tag in a comment is not a slot", () => {
	const slots = loadSlots({
		"Card.vue": `
			<template>
				<!-- an unconditional <slot> leaves a node here -->
				<slot name="footer" />
			</template>
		`,
	})

	assert.deepEqual(slots, [{ name: "footer", type: "named" }])
})

test("fixed names survive beside names that are only known at run time", () => {
	const slots = loadSlots({
		"Card.vue": `
			<template><div /></template>
			<script setup lang="ts">
			type Kind = { type: "email" } | { type: "comment" }
			defineSlots<{ [K in Kind as \`item-\${K["type"]}\`]?: () => any } & { load_more?: () => any }>()
			</script>
		`,
	})

	assert.deepEqual(slots, [{ name: "load_more", type: "named" }])
})

test("an edit to an imported slots type reloads the component's slots", () => {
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
		plugin.load.call({ addWatchFile: (file) => watched.push(file) }, id)
		assert.ok(watched.includes(types))

		const server = { moduleGraph: { getModuleById: (moduleId) => moduleId } }
		assert.equal(plugin.handleHotUpdate({ file: types, modules: [], server }), undefined)

		fs.writeFileSync(types, "export interface CardSlots { header?: () => any; footer?: () => any }")
		assert.deepEqual(plugin.handleHotUpdate({ file: types, modules: [], server }), [id])
	})
})
