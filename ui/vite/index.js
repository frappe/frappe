// Vite plugin for apps that consume @framework/ui.
//
// @framework/ui ships raw .vue/.ts source and is linked into the host app by
// symlink, so the host bundler compiles it in place. Its bare imports of shared
// singletons therefore resolve by realpath into a *second* copy unless deduped,
// which breaks provide/inject context (reka-ui especially) and doubles vue.
// This plugin forces those singletons to the host's single instance.
//
// Opt-in: add `frameworkUI()` to a consuming app's vite `plugins`. Apps that do
// not use @framework/ui need not add it. Pass `{ dedupe: [...] }` to extend the
// list with app-specific raw-source singletons.

import { readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const SINGLETONS = ["vue", "vue-router", "frappe-ui", "reka-ui", "dompurify"];

const packageRoot = path.resolve(fileURLToPath(import.meta.url), "../..");
const flowRoot = path.resolve(packageRoot, "../flow") + path.sep;
const flowCore = path.join(flowRoot, "harness/ui/core/src");

export default function frameworkUI(options = {}) {
	const extra = options.dedupe ?? [];
	const dedupe = [...new Set([...SINGLETONS, ...extra])];
	return [
		{
			name: "framework-ui-dedupe",
			config() {
				return {
					resolve: {
						dedupe,
						alias: [{ find: /^@flow\/ui-core(?=\/|$)/, replacement: flowCore }],
					},
				};
			},
		},
		resolveOwnDependencies(),
		resolveFlowDependencies(),
		resolveOptionalPeers(),
	];
}

// This package's deps (vue, frappe-ui, leaflet, …) live beside the host app: a
// bench installs node_modules there, never beside this repo's source.
function resolveOwnDependencies() {
	let hostImporter;
	return {
		name: "framework-ui-deps",
		configResolved(config) {
			hostImporter = path.join(config.root, "index.html");
		},
		// Unenforced, so vite resolves first and this only sees what the walk up
		// from this package's realpath missed. Bare specifiers only.
		resolveId(source, importer) {
			if (!importer?.startsWith(packageRoot)) return null;
			if (/^[./]/.test(source)) return null;
			return this.resolve(source, hostImporter);
		},
	};
}

// Flow's chat (`@framework/ui/FlowChat`) resolves its packages in the host only. The walk up from
// its source reaches frappe's own node_modules, whose highlight.js and @vueuse/core are Desk's
// older majors, so a package the host lacks is an error, not a fallback. frappe-ui's dialog stack
// has no public export yet, so `frappe-ui/src/` maps to the host's frappe-ui source, past its
// exports map.
function resolveFlowDependencies() {
	let hostImporter;
	let frappeUISource;
	return {
		name: "framework-ui-flow-deps",
		enforce: "pre",
		configResolved(config) {
			hostImporter = path.join(config.root, "index.html");
		},
		async resolveId(source, importer) {
			if (!importer?.startsWith(flowRoot)) return null;
			if (/^[./\0]/.test(source) || path.isAbsolute(source)) return null;
			if (source.startsWith("frappe-ui/src/")) {
				// the root export is src/index.ts, unless the app pre-bundles frappe-ui
				if (!frappeUISource) {
					const entry = await this.resolve("frappe-ui", hostImporter, {
						skipSelf: true,
					});
					if (!entry?.id.endsWith(path.join("src", "index.ts")))
						this.error(
							"Flow's chat needs frappe-ui installed in this app and compiled from source: " +
								"leave it out of optimizeDeps."
						);
					frappeUISource = path.dirname(entry.id);
				}
				return this.resolve(
					path.join(frappeUISource, source.slice("frappe-ui/src/".length)),
					importer,
					{ skipSelf: true }
				);
			}
			const resolved = await this.resolve(source, hostImporter, { skipSelf: true });
			if (resolved) return resolved;
			this.error(
				`${source}, which Flow's chat imports, is not installed in this app. ` +
					"Add it to the app's package.json (see @framework/ui's README, Flow's chat)."
			);
		},
	};
}

// Vite stubs an optional peer (CodeMirror's languages, …) that the walk up from this package's
// realpath misses, before the fallback above runs; the host app installs the ones it uses.
function resolveOptionalPeers() {
	const { peerDependenciesMeta = {} } = JSON.parse(
		readFileSync(path.join(packageRoot, "package.json"), "utf8")
	);
	let hostImporter;
	return {
		name: "framework-ui-optional-peers",
		enforce: "pre",
		configResolved(config) {
			hostImporter = path.join(config.root, "index.html");
		},
		resolveId(source, importer) {
			if (!importer?.startsWith(packageRoot)) return null;
			const name = source.split("/", source.startsWith("@") ? 2 : 1).join("/");
			if (!peerDependenciesMeta[name]?.optional) return null;
			return this.resolve(source, hostImporter, { skipSelf: true });
		},
	};
}
