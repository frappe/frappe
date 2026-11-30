import fs from "fs"
import { babelParse, parse, resolveTypeElements, walk } from "vue/compiler-sfc"
import { parseSlotsFromTemplate } from "../src/utils/slotParser.js"

const QUERY = "?slots"
const PREFIX = "\0slots:"
const DECLARES_SLOTS = /defineSlots|SlotsType/

/**
 * `import slots from "./Button.vue?slots"` gives the slots of Button.vue. The editor needs
 * only these from the component libraries, so their sources stay out of its bundle.
 */
export default function componentSlots() {
	const served = new Map()

	return {
		name: "studio-component-slots",
		enforce: "pre",

		async resolveId(source, importer) {
			if (!source.endsWith(QUERY)) return null
			const resolved = await this.resolve(source.slice(0, -QUERY.length), importer, { skipSelf: true })
			return resolved && PREFIX + resolved.id
		},

		load(id) {
			if (!id.startsWith(PREFIX)) return null
			const file = id.slice(PREFIX.length)
			this.addWatchFile(file)
			served.set(file, JSON.stringify(getSlots(file)))
			return `export default ${served.get(file)}`
		},

		// Vite does not link a virtual module to its file, so a component edited in dev kept its
		// old slots. Reload only when the slots changed, so other edits still update in place.
		handleHotUpdate({ file, modules, server }) {
			if (!served.has(file) || served.get(file) === JSON.stringify(getSlots(file))) return
			return [...modules, server.moduleGraph.getModuleById(PREFIX + file)]
		},
	}
}

// A template misses the slots it passes on under a dynamic name (`<slot :name="name">`) and the
// ones a render function draws, and the declared type misses the ones nobody typed, so a
// component's slots are both lists together.
function getSlots(file) {
	const source = fs.readFileSync(file, "utf-8")
	const slots = parseSlotsFromTemplate(source)
	const found = new Set(slots.map((slot) => slot.name))
	for (const name of getDeclaredSlotNames(file, source)) {
		if (!found.has(name)) slots.push({ name, type: name === "default" ? "default" : "named" })
	}
	return slots
}

function getDeclaredSlotNames(file, source) {
	if (!DECLARES_SLOTS.test(source)) return []
	const { script, scriptSetup } = parse(source, { filename: file }).descriptor
	const content = [scriptSetup, script].find((block) => DECLARES_SLOTS.test(block?.content))?.content
	if (!content) return []
	const ast = babelParse(content, { sourceType: "module", plugins: ["typescript"] }).program.body
	const type = findSlotsType(ast)
	if (!type) return []

	const context = {
		filename: file,
		source: content,
		ast,
		options: { fs: { fileExists: fs.existsSync, readFile: (path) => fs.readFileSync(path, "utf-8") } },
		error(message) {
			throw new Error(message)
		},
	}
	return resolveSlotNames(context, type)
}

// A part with no fixed list of keys, such as a mapped type, gives no names. It must not hide
// the names of the other parts.
function resolveSlotNames(context, type) {
	if (type.type === "TSIntersectionType") return type.types.flatMap((part) => resolveSlotNames(context, part))
	try {
		return Object.keys(resolveTypeElements(context, type).props)
	} catch {
		return []
	}
}

// `defineSlots<T>()` in script setup, or `slots: Object as SlotsType<T>` in component options
function findSlotsType(ast) {
	let type
	walk(
		{ type: "Program", body: ast },
		{
			enter(node) {
				const isDefineSlots = node.type === "CallExpression" && node.callee.name === "defineSlots"
				const isSlotsType = node.type === "TSTypeReference" && node.typeName.name === "SlotsType"
				if (isDefineSlots || isSlotsType) type = node.typeParameters?.params[0]
			},
		},
	)
	return type
}
