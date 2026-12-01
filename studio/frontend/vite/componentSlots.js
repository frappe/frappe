import fs from "fs"
import { babelParse, invalidateTypeCache, parse, resolveTypeElements, walk } from "vue/compiler-sfc"

// a file fetched at run time has a cache key after the query
const QUERY = /\?slots(&.*)?$/
const PREFIX = "\0slots:"
const DECLARES_SLOTS = /defineSlots|SlotsType/

/**
 * `import slots from "./Button.vue?slots"` gives the slots of Button.vue. The editor needs
 * only these from the component libraries, so their sources stay out of its bundle.
 */
export default function componentSlots() {
	// component file -> the slots last served and the type files they came from
	const served = new Map()
	let watcher

	return {
		name: "studio-component-slots",
		enforce: "pre",

		// The editor fetches the slots of an app's own component again when the file changes
		// (studio:file-changed). This listener runs before that event is sent, so the fetch
		// gets the new slots.
		configureServer(server) {
			watcher = server.watcher
			watcher.on("change", (file) => {
				const module = server.moduleGraph.getModuleById(PREFIX + file)
				if (module) server.moduleGraph.invalidateModule(module)
			})
		},

		async resolveId(source, importer) {
			if (!QUERY.test(source)) return null
			const resolved = await this.resolve(source.replace(QUERY, ""), importer, { skipSelf: true })
			return resolved && PREFIX + resolved.id
		},

		load(id) {
			if (!id.startsWith(PREFIX)) return null
			const file = id.slice(PREFIX.length)
			const entry = readSlots(file)
			served.set(file, entry)
			// not addWatchFile: in dev it also makes each file an import of this module, and
			// then any edit to a component reloads the page
			watcher?.add([file, ...entry.typeFiles])
			return `export default ${entry.slots}`
		},

		// Vite does not link a virtual module to the files it was made from, so a component or
		// a slots type edited in dev kept its old slots. Reload only the components whose slots
		// changed, so other edits still update in place. Nothing imports the slots of an app's
		// own component, and to return that module would reload the whole editor.
		handleHotUpdate({ file, modules, server }) {
			invalidateTypeCache(file)
			const changed = [...served]
				.filter(([component, entry]) => [component, ...entry.typeFiles].includes(file))
				.filter(([component, entry]) => entry.slots !== readSlots(component).slots)
				.map(([component]) => server.moduleGraph.getModuleById(PREFIX + component))
				.filter((module) => module.importers.size)
			if (changed.length) return [...modules, ...changed]
		},
	}
}

// A template misses the slots it passes on under a dynamic name (`<slot :name="name">`) and the
// ones a render function draws, and the declared type misses the ones nobody typed, so a
// component's slots are both lists together.
function readSlots(file) {
	const source = fs.readFileSync(file, "utf-8")
	const slots = parseSlotsFromTemplate(source)
	const found = new Set(slots.map((slot) => slot.name))
	const declared = readDeclaredSlots(file, source)
	for (const name of declared.names) {
		if (!found.has(name)) slots.push({ name, type: name === "default" ? "default" : "named" })
	}
	return { slots: JSON.stringify(slots), typeFiles: declared.typeFiles }
}

function parseSlotsFromTemplate(template) {
	const slots = new Map()

	// a comment can name a slot tag without drawing one
	const markup = template.replace(/<!--[\s\S]*?-->/g, "")

	for (const [, attributes] of markup.matchAll(/<slot\b([^>]*)>/gi)) {
		// `<slot :name="…">` is a dynamic forwarder (e.g. Link → Combobox), not a real
		// default slot — skip it rather than misreading the missing static name as "default"
		if (/:name\s*=/i.test(attributes)) continue
		const named = attributes.match(/(?:^|\s)name\s*=\s*["']([^"']*)["']/i)
		const name = named?.[1] || "default"
		if (!slots.has(name)) {
			slots.set(name, { name, type: named ? "named" : "default" })
		}
	}
	return [...slots.values()]
}

function readDeclaredSlots(file, source) {
	const none = { names: [], typeFiles: [] }
	if (!DECLARES_SLOTS.test(source)) return none
	const { script, scriptSetup } = parse(source, { filename: file }).descriptor
	const content = [scriptSetup, script].find((block) => DECLARES_SLOTS.test(block?.content))?.content
	if (!content) return none
	const ast = babelParse(content, { sourceType: "module", plugins: ["typescript"] }).program.body
	const type = findSlotsType(ast)
	if (!type) return none

	const context = {
		filename: file,
		source: content,
		ast,
		deps: new Set(),
		options: { fs: { fileExists: fs.existsSync, readFile: (path) => fs.readFileSync(path, "utf-8") } },
		error(message) {
			throw new Error(message)
		},
	}
	return { names: resolveSlotNames(context, type), typeFiles: [...context.deps] }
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
