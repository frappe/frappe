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

	// not addWatchFile: in dev it also makes each file an import of the slots module, and
	// then any edit to a component reloads the page
	function track(file) {
		const entry = readSlots(file)
		served.set(file, entry)
		watcher?.add([file, ...entry.typeFiles])
		return entry
	}

	return {
		name: "studio-component-slots",
		enforce: "pre",

		configureServer(server) {
			watcher = server.watcher
		},

		async resolveId(source, importer) {
			if (!QUERY.test(source)) return null
			const resolved = await this.resolve(source.replace(QUERY, ""), importer, { skipSelf: true })
			return resolved && PREFIX + resolved.id
		},

		load(id) {
			if (!id.startsWith(PREFIX)) return null
			return `export default ${track(id.slice(PREFIX.length)).slots}`
		},

		// Vite does not link a virtual module to the files it was made from, so a component or
		// a slots type edited in dev kept its old slots. Reload only the components whose slots
		// changed, so other edits still update in place. Nothing imports the slots of an app's
		// own component, and to return that module would reload the whole editor: the editor
		// gets the new slots in an event.
		handleHotUpdate: {
			// after plugin-vue, which returns its own list of modules and drops any other
			order: "post",
			handler({ file, modules, server }) {
				invalidateTypeCache(file)
				const changed = [...served]
					.filter(([component, entry]) => [component, ...entry.typeFiles].includes(file))
					.filter(([component, entry]) => entry.slots !== track(component).slots)
					.map(([component]) => server.moduleGraph.getModuleById(PREFIX + component))
				const imported = changed.filter((module) => module.importers.size)
				for (const module of changed.filter((module) => !module.importers.size)) {
					server.moduleGraph.invalidateModule(module)
					const component = module.id.slice(PREFIX.length)
					const data = { file: component, slots: JSON.parse(served.get(component).slots) }
					server.ws.send({ type: "custom", event: "studio:component-slots-changed", data })
				}
				if (imported.length) return [...modules, ...imported]
			},
		},
	}
}

// A template misses the slots it passes on under a dynamic name (`<slot :name="name">`) and the
// ones a render function draws, and the declared type misses the ones nobody typed, so a
// component's slots are both lists together.
function readSlots(file) {
	const { descriptor } = parse(fs.readFileSync(file, "utf-8"), { filename: file })
	const declared = readDeclaredSlots(file, descriptor)
	const names = new Set([...readTemplateSlots(descriptor.template?.ast), ...declared.names])
	return { slots: JSON.stringify([...names]), typeFiles: declared.typeFiles }
}

const ATTRIBUTE = 6
const DIRECTIVE = 7

function readTemplateSlots(node) {
	if (!node) return []
	const names = (node.children ?? []).flatMap(readTemplateSlots)
	if (node.tag !== "slot") return names
	// `<slot :name="…">` passes a slot on under a name that is only known at run time
	const isDynamic = node.props.some((prop) => prop.type === DIRECTIVE && prop.arg?.content === "name")
	if (isDynamic) return names
	const name = node.props.find((prop) => prop.type === ATTRIBUTE && prop.name === "name")?.value?.content
	return [name || "default", ...names]
}

function readDeclaredSlots(file, { script, scriptSetup }) {
	const none = { names: [], typeFiles: [] }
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
