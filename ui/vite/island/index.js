// The island build preset. It sets everything the mount contract depends on, so
// an app supplies only its entry list. Usage and options in ../../README.md.
//
// The preset runs one Vite build for all of an app's islands. Rollup then lifts
// what two entries share into a chunk both import. The app pays for Vue and
// frappe-ui once, whatever the island count.
// ../../island/decisions/0002-an-app-builds-its-islands-together.md
//
// Three jobs remain. The preset compiles the app's stylesheet from what the bundle
// is made of. It weighs each island against a budget. It registers the built
// files under the asset keys the desk loader resolves.

import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import zlib from "node:zlib";

import frameworkUI from "../index.js";
import {
	ISLAND_BUILD_FOLDERS,
	benchPaths,
	findBenchRoot,
	islandCssKey,
	islandJsKey,
	notifyRebuild,
	writeIslandAssets,
} from "./assets.js";
import containerQueries from "./container-queries.js";
import deskFonts from "./desk-fonts.js";
import { writeInputsStamp } from "./inputs.js";
import ownState from "./own-state.js";
import rootToHost from "./root-to-host.js";
import { bundleSources } from "./tailwind-scan.js";
import {
	writeIslandApplyConfig,
	writeIslandTailwindConfig,
	writeIslandTailwindEntry,
} from "./tailwind.js";
import { interop, loadTools } from "./tools.js";
import { islandVue } from "./vue.js";

/**
 * Bytes of JS plus CSS one island may load, before compression.
 *
 * This is a backstop, not a target. An island carries its own Vue, its own
 * frappe-ui and its own preflight, so the floor is high. Measured:
 *
 * - the fixture in `tests/`, one frappe-ui Button: 288 kB
 * - the Insights dashboard island, a grid of live charts: 1.78 MB
 * - an entry that reached into the Insights SPA's router graph: 2.3 MB of JS
 *
 * The default sits above the working islands and below that failure. An app
 * pins `budget` to its own first clean build, where the number is meaningful.
 */
export const DEFAULT_BUDGET = 2 * 1024 * 1024;

/** The CSS module every entry gets. It holds the place of the Tailwind sheet. */
const TAILWIND_ENTRY = "virtual:island.css";

/**
 * A rule that stands in for the Tailwind sheet in the bundle's stylesheet, and
 * survives minification unchanged, so the sheet can take its place.
 */
const SHEET_PLACEHOLDER = ".island-tailwind-sheet{--island-tailwind-sheet:1}";
const SHEET_PLACEHOLDER_RULE =
	/\.island-tailwind-sheet\s*\{\s*--island-tailwind-sheet:\s*1;?\s*\}/;

/**
 * Build every island of an app.
 *
 * @param {Object} options
 * @param {string} options.app       frappe app the output belongs to, e.g. `insights`
 * @param {string} options.root      the app's frontend directory (the vite root)
 * @param {Object<string,string>} options.entries  bundle name → entry file
 * @param {string} [options.subdir]  output directory under the app's dist. One
 *        build owns everything under it, so a second build writing for the same
 *        app passes its own. Defaults to `island`
 * @param {number} [options.budget]  bytes of JS + CSS one island may load. Over it, the build warns
 * @param {string[]} [options.tailwindPlugins]  the app's Tailwind plugins, by module specifier
 * @param {(string|RegExp)[]} [options.forbiddenImports]  fail the build on a matching import
 * @param {import('vite').PluginOption[]} [options.plugins]  extra plugins
 * @param {boolean} [options.production]
 * @param {boolean} [options.watch]
 * @param {boolean} [options.containerQueries]  lay each island out by its own
 *        width: width media queries become container queries on the island's host
 * @param {boolean} [options.stampInputs]  record the build's inputs beside its
 *        output, for `islandsUnchanged` in ./inputs.js
 */
export async function buildIslands(options) {
	const context = await islandContext(options);
	const names = Object.keys(context.entries);

	console.log(
		`[island] building ${names.length} island(s) for ${context.app} ` +
			`[mode=${context.mode}${context.watch ? ", watch" : ""}]`
	);

	const result = await context.tools.vite.build(islandConfig(context));

	if (context.watch && typeof result?.on === "function")
		result.on("event", (event) => {
			if (event.code === "ERROR") console.error("[island]", event.error?.message);
		});
}

/** Everything the config is derived from, resolved once. */
export async function islandContext(options) {
	if (!options.app) throw new Error("island: `app` is required");
	if (!options.root) throw new Error("island: `root` is required");
	if (!Object.keys(options.entries ?? {}).length) throw new Error("island: no entries to build");

	// Vite reports module ids as real paths. A root reached through a symlink
	// would never match the entry it resolves to.
	const root = fs.realpathSync(path.resolve(options.root));

	const entries = Object.fromEntries(
		Object.entries(options.entries).map(([name, file]) => {
			if (!/^[\w.-]+$/.test(name))
				throw new Error(
					`island: entry name "${name}" must be a bare word. It becomes ` +
						"an assets.json key and an output file name."
				);
			return [name, fs.realpathSync(path.resolve(root, file))];
		})
	);

	return {
		...options,
		root,
		entries,
		paths: benchPaths(findBenchRoot(root), options.app, options.subdir),
		mode: options.production ? "production" : "development",
		budget: options.budget ?? DEFAULT_BUDGET,
		tools: await loadTools(root),
	};
}

/** The one vite config that builds all of an app's islands. */
export function islandConfig(context) {
	const { tools } = context;
	const entryPaths = new Set(Object.values(context.entries));

	return {
		root: context.root,
		base: `${context.paths.urlPrefix}/`,
		configFile: false,
		envFile: false,
		publicDir: false,
		mode: context.mode,
		logLevel: "warn",
		define: {
			__VUE_OPTIONS_API__: "true",
			__VUE_PROD_DEVTOOLS__: "false",
			__VUE_PROD_HYDRATION_MISMATCH_DETAILS__: "false",
		},
		css: { postcss: { plugins: stylePlugins(context, writeIslandApplyConfig(context)) } },
		plugins: [
			// The mount contract is `@framework/ui` source the app compiles in
			// place, so its own bare imports resolve against the app.
			...frameworkUI(),
			// `pre`, so this plugin claims `~icons/lucide/<name>` first.
			{ ...tools.lucideIcons.lucideIconsPlugin(), enforce: "pre" },
			ownState(),
			tailwindEntry(entryPaths, context.containerQueries),
			ownFrappeUIState(`${context.app}/${context.subdir ?? ""}`),
			...(context.forbiddenImports?.length
				? [forbiddenImports(context.forbiddenImports)]
				: []),
			islandVue(interop(tools.vue)),
			hoistTransitiveImports(),
			islandStylesheet(context),
			...(context.stampInputs ? [cssImports(context)] : []),
			emptyOwnOutput(context.paths.distDir),
			emitIslands(context),
			...(context.plugins ?? []),
		],
		build: {
			outDir: context.paths.distDir,
			// `emptyOwnOutput` empties it instead, around a nested build's folder.
			emptyOutDir: false,
			minify: context.mode === "production",
			sourcemap: false,
			// One stylesheet for the app, adopted into every island's shadow
			// root. ../../island/decisions/0004-an-app-ships-one-island-stylesheet.md
			cssCodeSplit: false,
			modulePreload: false,
			reportCompressedSize: false,
			target: "esnext",
			rollupOptions: {
				input: context.entries,
				// Desk imports an island for its `mount` export. Without this
				// flag Vite treats each entry as an app entry, drops its
				// exports, and tree-shakes the island away.
				preserveEntrySignatures: "exports-only",
				output: {
					format: "es",
					entryFileNames: "[name].island.[hash].js",
					chunkFileNames: "chunks/[name].[hash].js",
					// Rollup 4 reports `names`, and Vite's extracted
					// stylesheet arrives with `name` alone.
					assetFileNames: (asset) =>
						(asset.names?.[0] ?? asset.name ?? "").endsWith(".css")
							? `${context.app}.island.[hash][extname]`
							: "assets/[name].[hash][extname]",
				},
			},
			watch: context.watch ? {} : null,
		},
	};
}

/**
 * Empty the build's own output before it is written: the files in its
 * directory, `chunks/` and `assets/`. An entry the app dropped leaves in the
 * same build. Any other folder holds another build's output, such as an app's
 * page islands in `island/pages/`, and stays.
 */
function emptyOwnOutput(distDir) {
	return {
		name: "island-empty-own-output",
		renderStart() {
			if (!fs.existsSync(distDir)) return;
			for (const entry of fs.readdirSync(distDir, { withFileTypes: true }))
				if (!entry.isDirectory() || ISLAND_BUILD_FOLDERS.has(entry.name))
					fs.rmSync(path.join(distDir, entry.name), { recursive: true, force: true });
		},
	};
}

/**
 * Give every entry the place of the app's Tailwind sheet. The preset owns what
 * the sheet holds, so the app writes no directives.
 *
 * All entries import the same virtual module, and `cssCodeSplit: false` collects
 * the build's CSS into one file, so the stylesheet holds the place once.
 */
function tailwindEntry(entryPaths, hostContainer) {
	const source = hostContainer
		? `${SHEET_PLACEHOLDER}\n:host{container-type:inline-size}\n`
		: `${SHEET_PLACEHOLDER}\n`;
	return {
		name: "island-tailwind-entry",
		enforce: "pre",
		resolveId(source) {
			return source === TAILWIND_ENTRY ? TAILWIND_ENTRY : null;
		},
		load(id) {
			return id === TAILWIND_ENTRY ? source : null;
		},
		transform(code, id) {
			if (!entryPaths.has(id.split("?")[0])) return null;
			return { code: `import "${TAILWIND_ENTRY}";\n${code}`, map: null };
		},
	};
}

/** The preset's PostCSS plugins of an island stylesheet, Tailwind first. */
function stylePlugins(context, tailwindConfig) {
	const { tools } = context;
	return [
		interop(tools.tailwindcss)(tailwindConfig),
		interop(tools.autoprefixer),
		rootToHost,
		deskFonts,
		...(context.containerQueries ? [containerQueries] : []),
	];
}

/**
 * Put the Tailwind sheet into the bundle's stylesheet, scanned from the modules
 * of this same build.
 *
 * The bundle is built once. Its module list is only known at the end of it, so
 * the sheet is compiled then, and takes the place the entries' placeholder kept,
 * ahead of the components' own styles. Under `watch` every rebuild scans again,
 * so a newly imported file is always in the scan.
 * ../../island/decisions/0003-tailwind-scans-the-module-list-not-a-glob.md
 */
function islandStylesheet(context) {
	let bundlePlugins = [];

	return {
		name: "island-stylesheet",
		// The app's own PostCSS plugins arrive through its Vite plugins, after
		// the preset's. The sheet goes through them as the bundle's CSS does.
		configResolved(config) {
			bundlePlugins = config.css.postcss?.plugins ?? [];
		},
		generateBundle: {
			order: "post",
			async handler(_options, bundle) {
				const css = Object.values(bundle).find(
					(node) => node.type === "asset" && node.fileName.endsWith(".css")
				);
				if (!css) this.error("island: the build emitted no stylesheet");

				const modules = new Set();
				for (const node of Object.values(bundle))
					if (node.type === "chunk")
						for (const id of Object.keys(node.modules)) modules.add(id);

				const source = String(css.source);
				if (!SHEET_PLACEHOLDER_RULE.test(source))
					this.error("island: the stylesheet lost the place of its Tailwind sheet");

				const tailwind = writeIslandTailwindConfig(context, bundleSources(modules));
				const sheet = await buildTailwindSheet(context, tailwind, bundlePlugins);
				const stylesheet = source.replace(SHEET_PLACEHOLDER_RULE, () => sheet);

				// The name's hash covers the sheet, or a class added to a template
				// would ship under the name of the stylesheet before it.
				delete bundle[css.fileName];
				this.emitFile({
					type: "asset",
					fileName: `${context.app}.island.${contentHash(stylesheet)}.css`,
					source: stylesheet,
				});
			},
		},
	};
}

/**
 * Compile the Tailwind sheet on its own, through Vite's CSS pipeline, so it is
 * minified the same way as the rest of the stylesheet. It compiles only the
 * directives, so it costs the Tailwind pass and nothing else.
 *
 * The bundle's PostCSS plugins follow, in their order, with the scanning
 * Tailwind in place of the one that only resolves `@apply`.
 */
async function buildTailwindSheet(context, tailwindConfig, bundlePlugins) {
	const entry = writeIslandTailwindEntry(context);
	const plugins = [
		interop(context.tools.tailwindcss)(tailwindConfig),
		...bundlePlugins.filter((plugin) => plugin.postcssPlugin !== "tailwindcss"),
	];
	const result = await context.tools.vite.build({
		root: context.root,
		base: `${context.paths.urlPrefix}/`,
		configFile: false,
		envDir: false,
		publicDir: false,
		mode: context.mode,
		logLevel: "warn",
		css: { postcss: { plugins } },
		build: {
			write: false,
			watch: null,
			minify: context.mode === "production",
			reportCompressedSize: false,
			target: "esnext",
			rollupOptions: { input: entry },
		},
	});

	const outputs = (Array.isArray(result) ? result : [result]).flatMap((build) => build.output);
	const sheet = outputs.find((node) => node.type === "asset" && node.fileName.endsWith(".css"));
	return sheet ? String(sheet.source).trim() : "";
}

/** A short hash of a file's content, for its name. */
function contentHash(source) {
	return crypto.createHash("sha256").update(source).digest("base64url").slice(0, 8);
}

/**
 * Give every entry a static import of each chunk it loads, as Rollup's
 * `hoistTransitiveImports` did. Rolldown has no such option. Without it the
 * browser finds a chunk's own imports only after that chunk arrives, one round
 * trip per level. Vite's `modulePreload` covers only HTML and dynamic imports.
 *
 * The imports go last, so every chunk still runs from its real importer first,
 * in the same order as before.
 */
function hoistTransitiveImports() {
	return {
		name: "island-hoist-transitive-imports",
		// Before hashing, so the entry's hash covers the imports added here.
		// The file names are still placeholders, which the bundler fills in.
		renderChunk(code, chunk, _options, { chunks }) {
			if (!chunk.isEntry) return null;

			const direct = new Set(chunk.imports);
			const seen = new Set();
			const queue = [...chunk.imports];
			while (queue.length) {
				const fileName = queue.pop();
				if (seen.has(fileName)) continue;
				seen.add(fileName);
				queue.push(...(chunks[fileName]?.imports ?? []));
			}

			const hoisted = [...seen].filter((fileName) => !direct.has(fileName));
			if (!hoisted.length) return null;

			const from = path.posix.dirname(chunk.fileName);
			return (
				code +
				hoisted
					.map((fileName) => `\nimport "./${path.posix.relative(from, fileName)}";`)
					.join("")
			);
		},
	};
}

/**
 * The files a stylesheet pulls in with `@import`, for the input stamp. PostCSS
 * inlines them, so they never become modules, and rolldown has no
 * `getWatchFiles` to list them after the build.
 */
function cssImports(context) {
	const IMPORT = /@import\s+(?:url\()?["']([^"']+)["']/g;
	return {
		name: "island-css-imports",
		enforce: "pre",
		buildStart() {
			context.cssImports = new Set();
		},
		async transform(code, id) {
			if (!/\.css(\?|$)/.test(id)) return null;
			const queue = [[code, id.split("?")[0]]];
			while (queue.length) {
				const [source, importer] = queue.pop();
				for (const [, spec] of source.matchAll(IMPORT)) {
					const file = (await this.resolve(spec, importer))?.id.split("?")[0];
					if (!file || context.cssImports.has(file) || !fs.existsSync(file)) continue;
					context.cssImports.add(file);
					queue.push([fs.readFileSync(file, "utf-8"), file]);
				}
			}
			return null;
		},
	};
}

/** Optional and app-local. Refuses an import the app decided not to allow. */
function forbiddenImports(patterns) {
	const matches = (source) =>
		patterns.some((pattern) =>
			pattern instanceof RegExp ? pattern.test(source) : source === pattern
		);

	return {
		name: "island-forbidden-imports",
		enforce: "pre",
		resolveId(source, importer) {
			if (matches(source))
				this.error(
					`island: ${source} is a forbidden import` +
						(importer ? ` (from ${importer})` : "")
				);
			return null;
		},
	};
}

/**
 * Weigh each island, check it against the budget, then register the whole
 * app's islands in assets.json.
 *
 * All of it sits in one `writeBundle` hook. It is the only hook a watcher
 * replays, and it sees the stylesheet under its final name, after
 * `islandStylesheet` puts the Tailwind sheet in. Rollup runs `writeBundle`
 * hooks in parallel, so a separate gate plugin could not run before this one.
 */
function emitIslands(context) {
	const { budget, paths } = context;

	return {
		name: "island-emit",
		async writeBundle(_options, bundle) {
			const css = Object.values(bundle).find((node) => node.fileName.endsWith(".css"));
			const style = css ? measure(css.source) : { raw: 0, gzip: 0 };

			const relMap = {};
			for (const [name, entry] of entryChunks(bundle)) {
				const js = sum(reachable(bundle, entry.fileName).map((n) => measure(n.code)));
				console.log(`[island] ${name}: ${report(js)} JS, ${report(style)} CSS`);

				// A warning, not an error. The budget is a number an app tunes as its
				// island grows. A build that stops leaves the island's assets on disk
				// with no `assets.json` entry, which is a broken island, for a size the
				// app may accept. `forbiddenImports` is the check that fails the build,
				// because it names a coupling instead of measuring one.
				if (js.raw + style.raw > budget)
					this.warn(
						`island ${name} loads ${kb(js.raw + style.raw)} of JS + CSS, ` +
							`over the ${kb(budget)} budget. An entry this size ` +
							"pulls in something it should not. Check the entry's " +
							"import graph, or raise `budget` deliberately."
					);

				relMap[islandJsKey(name)] = entry.fileName;
				if (css) relMap[islandCssKey(name)] = css.fileName;
			}

			const urls = await writeIslandAssets(paths, relMap);
			if (context.stampInputs)
				writeInputsStamp(context, [...this.getModuleIds(), ...context.cssImports], urls);
			await notifyRebuild(paths, urls, context.watch);
		},
	};
}

/** Entry name → its chunk. Rollup names an entry chunk after its input key. */
function entryChunks(bundle) {
	return Object.values(bundle)
		.filter((node) => node.type === "chunk" && node.isEntry)
		.map((chunk) => [chunk.name, chunk]);
}

/**
 * Every chunk the browser loads to run one entry.
 *
 * Static imports only. A dynamic import is work the island deferred, and
 * charging the entry for it would leave an island no way to defer anything.
 */
function reachable(bundle, entryFileName) {
	const seen = new Set();
	const queue = [entryFileName];

	while (queue.length) {
		const fileName = queue.pop();
		if (seen.has(fileName)) continue;
		const node = bundle[fileName];
		if (node?.type !== "chunk") continue;
		seen.add(fileName);
		queue.push(...node.imports);
	}

	return [...seen].map((fileName) => bundle[fileName]);
}

/* --------------------------------------------------------------- measuring */

function measure(source) {
	const buffer = Buffer.isBuffer(source) ? source : Buffer.from(source);
	return { raw: buffer.length, gzip: zlib.gzipSync(buffer, { level: 9 }).length };
}

const sum = (sizes) =>
	sizes.reduce((a, b) => ({ raw: a.raw + b.raw, gzip: a.gzip + b.gzip }), {
		raw: 0,
		gzip: 0,
	});

const kb = (bytes) => `${(bytes / 1024).toFixed(1)} kB`;
const report = ({ raw, gzip }) => `${kb(raw)} raw / ${kb(gzip)} gzip`;

const SINGLETON_KEY = "Symbol.for(`frappe-ui.${key}`)";

// an island's own Vue can't draw a dialog stack shared with the host page; drop this
// patch once frappe-ui scopes its state: https://github.com/frappe/frappe-ui/issues/1438
function ownFrappeUIState(scope) {
	return {
		name: "island-own-frappe-ui-state",
		// `pre`: the key is matched in the TypeScript source, before esbuild rewrites it
		enforce: "pre",
		transform(code, id) {
			if (!id.split("?")[0].endsWith("/frappe-ui/src/utils/moduleSingleton.ts")) return null;
			if (!code.includes(SINGLETON_KEY))
				this.error("frappe-ui's moduleSingleton key changed; update ownFrappeUIState");
			const own = SINGLETON_KEY.replace("frappe-ui.", `frappe-ui.island:${scope}.`);
			return { code: code.replace(SINGLETON_KEY, own), map: null };
		},
	};
}
