import {
	FRAPPE_UI_COMPONENTS,
	FRAPPE_UI_MOLECULES,
	FRAPPE_UI_EXPERIMENTAL_COMPONENTS,
	FRAPPE_UI_CHARTS,
	STUDIO_COMPONENTS,
	FRAMEWORK_UI_COMPONENTS,
} from "../runtime/utils/constants.js"
import { writeFileSync } from "fs"
import fs from "fs"
import { build } from "vite"
import tailwindcss from "tailwindcss"
import loadTailwindConfig from "tailwindcss/loadConfig.js"
import autoprefixer from "autoprefixer"
import vue from "@vitejs/plugin-vue"
import path from "node:path"
import { fileURLToPath } from "node:url"
import { parseArgs } from "node:util"
import frappeui from "frappe-ui/vite"
import frameworkui from "@framework/ui/vite"
import sharedDependencyResolver from "../../vite/sharedDependencyResolver.js"
import databaseAppImports from "../../vite/databaseAppImports.js"
import studioRootAlias from "../../vite/studioRootAlias.js"
import frameworkUIAlias from "../../vite/frameworkUIAlias.js"
import hostStylesheets from "../../vite/hostStylesheets.js"
import { mergeStudioAppConfigs } from "../../tailwind/studioAppConfigs.js"

const __dirname = fileURLToPath(new URL(".", import.meta.url))
// bench apps folder (scripts -> src -> frontend -> studio -> frappe -> apps)
const APPS_DIR = path.resolve(__dirname, "../../../../../")

// @framework/ui components are spread across the root barrel and per-widget subpath
// exports, so their imports must be grouped by source module. Components with a
// dedicated subpath export (grouped/heavier widgets) go here.
const FRAMEWORK_UI_IMPORT_SOURCES = {
	Filter: "@framework/ui/Filter",
	SortBy: "@framework/ui/SortBy",
	QuickFilter: "@framework/ui/QuickFilter",
	ColumnSettings: "@framework/ui/ColumnSettings",
	ListViewShell: "@framework/ui/ListView",
	FileUploadDialog: "@framework/ui/FileUpload",
	AttachmentsList: "@framework/ui/FileUpload",
	UploadTray: "@framework/ui/FileUpload",
}

// Components imported as named exports from the root "@framework/ui" barrel. Kept as
// an explicit allowlist (verified against apps/frappe/ui/src/index.ts and its
// Notifications/ActivityTimeline sub-barrels) rather than a silent fallback, so a new
// component can't emit an unresolvable barrel import — getFrameworkUIImports throws if
// a component is in neither map. Every FRAMEWORK_UI_COMPONENTS entry must be in exactly
// one of these two.
const FRAMEWORK_UI_BARREL_COMPONENTS = new Set([
	"FormLayout",
	"Link",
	"Grid",
	"Phone",
	"TableMultiSelect",
	"NotificationPanel",
	"NotificationItem",
	"ActivityTimeline",
	"EmailItem",
	"CommentItem",
	"EmailComposer",
	"CommentComposer",
])

// create a temp directory for app renderers in studio app folder
const TEMP_DIR = path.resolve(__dirname, "../../../../.temp-app-renderers")
if (!fs.existsSync(TEMP_DIR)) {
	fs.mkdirSync(TEMP_DIR, { recursive: true })
}

const { values: argv } = parseArgs({
	options: {
		app: { type: "string" },
		components: { type: "string" },
		"out-dir": { type: "string" },
		base: { type: "string" },
		"custom-components": { type: "string" },
		"page-scripts": { type: "string" },
		"component-scripts": { type: "string" },
		"router-file": { type: "string" },
		icons: { type: "string" },
		"app-folder": { type: "string" },
		"tailwind-content": { type: "string", multiple: true },
		"database-app": { type: "boolean" },
		"publish-as-island": { type: "boolean" },
	},
	strict: false,
})

if (!argv.app) {
	console.error("--app is required")
	process.exit(1)
}

await generateAppBuild(
	argv.app,
	argv.components,
	argv["out-dir"],
	argv.base,
	argv["custom-components"],
	argv["page-scripts"],
	argv["component-scripts"],
	argv.icons,
	argv["router-file"],
	argv["app-folder"],
	argv["tailwind-content"],
	argv["database-app"],
	argv["publish-as-island"],
)

export async function generateAppBuild(
	appName,
	components,
	outDir,
	base,
	customComponentsJson,
	pageScriptsJson,
	componentScriptsJson,
	icons,
	routerFile,
	appFolder,
	tailwindContent = [],
	databaseApp = false,
	publishAsIsland = false,
) {
	if (!appName) return
	if (databaseApp && !appFolder) throw new Error("--database-app requires --app-folder")

	const componentList = components ? components.split(",") : []
	const customComponents = customComponentsJson ? JSON.parse(customComponentsJson) : {}
	// pageScripts: [{ page_name, file_path }]
	const pageScripts = pageScriptsJson ? JSON.parse(pageScriptsJson) : []
	// componentScripts: { component_id: file_path }
	const componentScripts = componentScriptsJson ? JSON.parse(componentScriptsJson) : {}
	const componentSources = findComponentSources(componentList, customComponents)
	const appFile = writeTempFile(
		`app-${appName}.js`,
		getAppContent(componentSources, pageScripts, routerFile, componentScripts),
	)
	const entryFiles = {
		studioRenderer: writeTempFile(`renderer-${appName}.js`, getRendererContent(appName, publishAsIsland)),
	}
	if (publishAsIsland) {
		entryFiles.studioIsland = writeTempFile(`island-${appName}.js`, getIslandContent(appName))
	}
	const iconList = icons ? icons.split(",") : []
	try {
		await buildWithVite(appName, entryFiles, outDir, base, iconList, appFolder, tailwindContent, databaseApp)
	} finally {
		deleteTempFile(appFile)
		for (const file of Object.values(entryFiles)) {
			deleteTempFile(file)
		}
	}
}

function findComponentSources(appComponents, customComponents = {}) {
	const frappeUIComponents = []
	const frappeUIMolecules = []
	const frappeUIExperimentalComponents = []
	const frappeUICharts = []
	const frameworkUIComponents = []
	const studioComponents = []
	const missingComponents = []

	appComponents.forEach((component) => {
		if (FRAPPE_UI_COMPONENTS.includes(component)) {
			frappeUIComponents.push(component)
		} else if (FRAPPE_UI_MOLECULES.includes(component)) {
			frappeUIMolecules.push(component)
		} else if (FRAPPE_UI_EXPERIMENTAL_COMPONENTS.includes(component)) {
			frappeUIExperimentalComponents.push(component)
		} else if (FRAPPE_UI_CHARTS.includes(component)) {
			frappeUICharts.push(component)
		} else if (FRAMEWORK_UI_COMPONENTS.includes(component)) {
			frameworkUIComponents.push(component)
		} else if (STUDIO_COMPONENTS.includes(component)) {
			studioComponents.push(component)
		} else {
			missingComponents.push(component)
		}
	})

	if (missingComponents.length) {
		throw new Error(
			`Components used by this app are missing from the build lists: ` + `${missingComponents.join(", ")}`,
		)
	}
	return {
		frappeUIComponents,
		frappeUIMolecules,
		frappeUIExperimentalComponents,
		frappeUICharts,
		frameworkUIComponents,
		studioComponents,
		customComponents,
	}
}

function getRendererContent(appName, publishAsIsland) {
	const mountStyles = publishAsIsland
		? `import { mountAppStyles } from "@/runtime/data/builtAppStyles"
mountAppStyles(document.head)
`
		: ""
	return `import { setup, routerConfig } from "./app-${appName}.js"
import { mountApp } from "@/runtime/mountApp"
import { getAppConfig } from "@/runtime/router/app_router"
${mountStyles}
mountApp("#app", { app: getAppConfig(), setup, prepare: async () => routerConfig })`
}

function getIslandContent(appName) {
	return `import { setup, routerConfig } from "./app-${appName}.js"
import { mountIsland } from "@/runtime/mountIsland"

export function mount(el, context) {
	return mountIsland(el, context, { appName: ${JSON.stringify(appName)}, setup, routerConfig })
}`
}

function getAppContent(componentSources, pageScripts = [], routerFile = null, componentScripts = {}) {
	const {
		frappeUIComponents,
		frappeUIMolecules,
		frappeUIExperimentalComponents,
		frappeUICharts,
		frameworkUIComponents,
		studioComponents,
		customComponents,
	} = componentSources
	const frappeUIImports =
		frappeUIComponents.length > 0 ? `import { ${frappeUIComponents.join(",\n ")} } from "frappe-ui";` : ""
	// Molecules ship from a dedicated subpath
	const frappeUIMoleculeImports =
		frappeUIMolecules.length > 0 ? `import { ${frappeUIMolecules.join(",\n ")} } from "frappe-ui/list";` : ""
	const frappeUIExperimentalImports =
		frappeUIExperimentalComponents.length > 0
			? `import { ${frappeUIExperimentalComponents.join(",\n ")} } from "frappe-ui/experimental";`
			: ""
	const frameworkUIImports = getFrameworkUIImports(frameworkUIComponents)
	const studioImports = studioComponents
		.map((comp) => `import ${comp} from "@/runtime/components/core/${comp}/${comp}.vue"`)
		.join("\n")
	const customComponentNames = Object.keys(customComponents)
	const customImports = customComponentNames
		.map((name) => `import ${name} from "${customComponents[name]}"`)
		.join("\n")

	const componentRegistrations = [
		...frappeUIComponents.map((comp) => `app.component("${comp}", ${comp})`),
		...frappeUIMolecules.map((comp) => `app.component("${comp}", ${comp})`),
		...frappeUIExperimentalComponents.map((comp) => `app.component("${comp}", ${comp})`),
		...frappeUICharts.map(
			(comp) =>
				`app.component("${comp}", defineAsyncComponent(() => import("frappe-ui/charts").then((charts) => charts.${comp})))`,
		),
		...frameworkUIComponents.map((comp) => `app.component("${comp}", ${comp})`),
		...studioComponents.map((comp) => `app.component("${comp}", ${comp})`),
		...customComponentNames.map((comp) => `app.component("${comp}", ${comp})`),
	].join("\n")

	// Per-page setup() modules keyed by page docname (code mode). The import() literals make
	// Rollup chunk each page script (and the modules it imports); codeStore loads them on
	// navigation.
	const pageScriptImport = pageScripts.length
		? `import { setPageScriptImporters } from "@/runtime/data/studioPageScripts"`
		: ""
	const pageScriptSetup = pageScripts.length
		? `setPageScriptImporters({
${pageScripts
	.map((p) => `	${JSON.stringify(p.page_name)}: () => import(${JSON.stringify(p.file_path)}),`)
	.join("\n")}
})`
		: ""

	// A chunk per component script, keyed by component id. componentStore loads one when a page
	// that uses the component loads.
	const componentScriptEntries = Object.entries(componentScripts)
	const componentScriptImport = componentScriptEntries.length
		? `import { setComponentScriptImporters } from "@/runtime/data/studioComponentScripts"`
		: ""
	const componentScriptSetup = componentScriptEntries.length
		? `setComponentScriptImporters({
${componentScriptEntries
	.map(
		([componentId, filePath]) => `	${JSON.stringify(componentId)}: () => import(${JSON.stringify(filePath)}),`,
	)
	.join("\n")}
})`
		: ""

	// An app without a router file falls back to Studio's own routing.
	const routerExport = routerFile
		? `export { default as routerConfig } from ${JSON.stringify(routerFile)}`
		: "export const routerConfig = undefined"

	return `import "@/runtime/index.css"
import "@/runtime/setupFrappeUIResource"
import { defineAsyncComponent } from "vue"
${routerExport}

${frappeUIImports}
${frappeUIMoleculeImports}
${frappeUIExperimentalImports}
${frameworkUIImports}
${studioImports}
${customImports}
${pageScriptImport}
${componentScriptImport}

${pageScriptSetup}
${componentScriptSetup}

export function setup(app) {
	${componentRegistrations}
}`
}

// Build one `import { … } from "<source>"` line per @framework/ui source module,
// since these components come from the root barrel plus several subpath exports.
function getFrameworkUIImports(frameworkUIComponents) {
	const bySource = {}
	for (const comp of frameworkUIComponents) {
		const source =
			FRAMEWORK_UI_IMPORT_SOURCES[comp] || (FRAMEWORK_UI_BARREL_COMPONENTS.has(comp) ? "@framework/ui" : null)
		if (!source) {
			throw new Error(
				`@framework/ui component "${comp}" has no import source. Add it to ` +
					`FRAMEWORK_UI_IMPORT_SOURCES (dedicated subpath) or FRAMEWORK_UI_BARREL_COMPONENTS ` +
					`(and ensure apps/frappe/ui/src/index.ts re-exports it).`,
			)
		}
		bySource[source] ||= []
		bySource[source].push(comp)
	}
	return Object.entries(bySource)
		.map(([source, comps]) => `import { ${comps.join(", ")} } from "${source}";`)
		.join("\n")
}

function writeTempFile(fileName, content) {
	const filePath = path.resolve(TEMP_DIR, fileName)

	writeFileSync(filePath, content)
	console.log(`Temporary file created at: ${filePath}`)
	return filePath
}

async function buildWithVite(
	appName,
	entryFiles,
	outDir,
	basePath,
	icons = [],
	appFolder,
	tailwindContent = [],
	databaseApp = false,
) {
	const publishAsIsland = Boolean(entryFiles.studioIsland)
	outDir = outDir || path.resolve(__dirname, `../../../../frappe/public/app_builds/${appName}`)
	basePath = basePath || `/assets/frappe/app_builds/${appName}/`

	console.log(`Building ${appName} with Vite`)
	await build({
		root: path.resolve(__dirname, "../"),
		base: basePath,
		plugins: [
			vue(),
			frappeui({
				frappeProxy: true,
				lucideIcons: true,
				buildConfig: false,
				jinjaBootData: false,
			}),
			// Before studioRootAlias, so it sees @app/ specifiers as written.
			databaseApp && databaseAppImports(appFolder, publishAsIsland),
			studioRootAlias(),
			sharedDependencyResolver(path.resolve(__dirname, "../../")),
			// resolves @framework/ui's own deps from studio's node_modules
			frameworkui(),
			publishAsIsland && hostStylesheets(),
		],
		resolve: {
			alias: [
				...frameworkUIAlias(APPS_DIR),
				// Built apps use compiled source and do not need the browser compiler or registry.
				{
					find: /^@\/runtime\/browserRuntime\/appRuntime$/,
					replacement: path.resolve(__dirname, "../runtime/browserRuntime/noBrowserRuntime.ts"),
				},
				{ find: "@", replacement: path.resolve(__dirname, "../") },
			],
			// keep vue/pinia/etc as single instances so studio modules (composables/stores)
			// share the app's runtime — Pinia breaks with duplicate copies
			dedupe: [
				"vue",
				"vue-router",
				"pinia",
				"frappe-ui",
				"@codemirror/state",
				"@codemirror/view",
				"@codemirror/language",
				"@lezer/common",
				"@lezer/highlight",
				"@lezer/lr",
			],
		},
		css: {
			postcss: {
				plugins: [tailwindcss(getAppTailwindConfig(appFolder, icons, tailwindContent)), autoprefixer()],
			},
		},
		build: {
			manifest: true,
			// an island adopts one stylesheet
			cssCodeSplit: !publishAsIsland,
			rolldownOptions: {
				input: entryFiles,
				preserveEntrySignatures: "exports-only",
			},
			outDir: outDir,
			emptyOutDir: true,
			target: "es2015",
			chunkSizeWarningLimit: 1000,
		},
		optimizeDeps: {
			include: ["showdown", "engine.io-client"],
		},
	})

	console.log(`Vite build completed for ${appName}`)
}

function getAppTailwindConfig(appFolder, appIconClasses, appTailwindContent) {
	const editorConfig = loadTailwindConfig(path.resolve(__dirname, "../../tailwind.config.js"))
	// The editor scans every studio app; an app build scans only its own pages
	const baseConfig = {
		...editorConfig,
		content: [
			...editorConfig.content.filter((entry) => !entry.includes("/*/studio/")),
			...appTailwindContent,
		],
	}
	const config = mergeStudioAppConfigs(baseConfig, appFolder ? [appFolder] : [])

	// The editor needs every icon for its picker. App builds replace that rule
	// with the app's icon classes to avoid shipping CSS for the entire icon set.
	const sharedSafelist = config.safelist.filter((entry) => entry.pattern?.source !== "^lucide-")

	return {
		...config,
		safelist: [...sharedSafelist, ...appIconClasses],
	}
}

function deleteTempFile(filePath) {
	try {
		fs.unlinkSync(filePath)
		console.log(`Deleted temporary file: ${filePath}`)
	} catch (error) {
		console.warn(`Could not delete temporary file: ${filePath} - ${error.message}`)
	}
}
