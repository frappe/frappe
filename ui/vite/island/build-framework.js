#!/usr/bin/env node
// The framework island build: the islands desk draws by default, such as
// `frappe.chart`.
//
//     node ui/vite/island/build-framework.js [--production] [--watch] [--force]
//
// A build whose inputs match the last one reuses its output. `--force` builds
// anyway, and `--watch` always builds. See ./inputs.js.
//
// Framework builds them like any app builds its own islands, into
// `dist/island/`, and apart from the page-island build. A broken page island
// cannot take these down with it. See
// ../../island/decisions/0015-framework-builds-its-own-islands.md.

import path from "node:path";

import { ISLAND_DIST_SUBDIR, benchPaths, findBenchRoot, retireIslandBuild } from "./assets.js";
import { frameworkIslands } from "./framework.js";
import { buildIslands } from "./index.js";
import { islandsUnchanged } from "./inputs.js";
import scopeToHost from "./scope-to-host.js";
import { TOOLCHAIN_ROOT as root, installToolchain, toolchainResolver } from "./toolchain.js";

const { entries, dirs } = frameworkIslands(path.dirname(root));

if (!Object.keys(entries).length) {
	console.log("[island] framework has no islands to build");
	process.exit(0);
}

const options = {
	app: "frappe",
	root,
	subdir: ISLAND_DIST_SUBDIR,
	entries,
	production: process.argv.includes("--production"),
	watch: process.argv.includes("--watch"),
	stampInputs: true,
	// Flow's chat sits in a panel beside the page, so it lays out by its own width
	containerQueries: true,
};

if (!options.watch && !process.argv.includes("--force") && islandsUnchanged(options)) {
	console.log("[island] framework islands are unchanged since the last build, so reusing them");
	process.exit(0);
}

installToolchain();

// a bench built before Flow's chat joined this build still registers it under dist/flow, which would
// claim its name. Remove after version 17
await retireIslandBuild(benchPaths(findBenchRoot(root), "frappe", "flow"));

// the launcher prefetches the chat's entry, so its code stays in the entry, not behind a stub
const wholeEntry = {
	name: "island-whole-entry",
	config: () => ({ build: { rollupOptions: { preserveEntrySignatures: "allow-extension" } } }),
};

await buildIslands({
	...options,
	plugins: [
		toolchainResolver(dirs),
		scopeToHost(path.join(path.dirname(root), "flow"), "data-flow"),
		wholeEntry,
	],
});
