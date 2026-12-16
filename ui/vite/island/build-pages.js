#!/usr/bin/env node
// The page-island build: every Frappe UI page of an app, one build per app.
//
//     node ui/vite/island/build-pages.js [--apps a,b] [--production] [--watch] [--force]
//
// Without `--apps` it builds every app on the bench. A build whose inputs match
// the last one reuses its output. `--force` builds anyway, and `--watch` always
// builds. See ./inputs.js.
//
// Each app's pages build on their own, into `<app>/dist/island/pages/`, so the
// app's prebuilt assets carry them and a bench that installs the app builds
// nothing. The pages of one app share a chunk for vue and one for frappe-ui. See
// ../../island/decisions/0018-each-app-builds-its-page-islands.md.
//
// The vite root is `island-toolchain/` beside `ui/`, which exists only to hold
// the build's own dependencies. A page island therefore compiles against
// framework's frappe-ui and nothing of the app's. An island that needs the
// app's own code has outgrown this build and belongs in the app's frontend, as
// a normal island.

import fs from "node:fs";

import { benchPaths, findBenchRoot, loadFrappeBuildUtils, retireIslandBuild } from "./assets.js";
import { buildIslands } from "./index.js";
import { islandsUnchanged } from "./inputs.js";
import { LEGACY_PAGE_ISLAND_SUBDIR, PAGE_ISLAND_SUBDIR, discoverPageIslands } from "./pages.js";
import { TOOLCHAIN_ROOT as root, installToolchain, toolchainResolver } from "./toolchain.js";

const benchRoot = findBenchRoot(root);

const utils = loadFrappeBuildUtils(benchRoot);
if (!utils) {
	console.error(`[island] no frappe at ${benchRoot}/apps/frappe, so no apps to read pages from`);
	process.exit(1);
}

const production = process.argv.includes("--production");
const watch = process.argv.includes("--watch");
const force = process.argv.includes("--force");

// The bench-wide build wrote every app's pages into framework's dist. Retiring it drops them all,
// so this run builds every app's. Remove after version 17
const retired = await retireIslandBuild(
	benchPaths(benchRoot, "frappe", LEGACY_PAGE_ISLAND_SUBDIR)
);
const apps = retired ? utils.app_list : requestedApps();

let installed = false;
for (const app of apps) {
	const { entries, dirs } = discoverPageIslands(benchRoot, app);
	const paths = benchPaths(benchRoot, app, PAGE_ISLAND_SUBDIR);

	// The app's last page may have just been deleted.
	if (!Object.keys(entries).length) {
		if (fs.existsSync(paths.distDir)) await retireIslandBuild(paths);
		continue;
	}

	const options = { app, root, subdir: PAGE_ISLAND_SUBDIR, entries, production, watch };
	if (!watch && !force && islandsUnchanged(options)) {
		console.log(
			`[island] ${app}'s page islands are unchanged since the last build, so reusing them`
		);
		continue;
	}

	if (!installed) installToolchain();
	installed = true;
	await buildIslands({ ...options, stampInputs: true, plugins: [toolchainResolver(dirs)] });
}

/** The apps `--apps` names, or every app on the bench without it. */
function requestedApps() {
	const index = process.argv.indexOf("--apps");
	if (index === -1) return utils.app_list;

	const names = process.argv[index + 1];
	if (!names || names.startsWith("--")) {
		console.error("[island] --apps takes a comma-separated list of apps");
		process.exit(1);
	}
	const apps = names.split(",");
	const missing = apps.filter((app) => !utils.app_list.includes(app));
	if (missing.length)
		console.warn(`[island] not on this bench, so skipped: ${missing.join(", ")}`);
	return apps.filter((app) => utils.app_list.includes(app));
}
