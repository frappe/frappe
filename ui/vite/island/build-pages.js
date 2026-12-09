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

import { benchPaths, findBenchRoot, loadFrappeBuildUtils, writeIslandAssets } from "./assets.js";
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

const appsArg = process.argv.indexOf("--apps");
const apps =
	appsArg === -1
		? utils.app_list
		: process.argv[appsArg + 1].split(",").filter((app) => utils.app_list.includes(app));

const production = process.argv.includes("--production");
const watch = process.argv.includes("--watch");
const force = process.argv.includes("--force");

const legacy = benchPaths(benchRoot, "frappe", LEGACY_PAGE_ISLAND_SUBDIR);
if (fs.existsSync(legacy.distDir) || registers(legacy)) await clear(legacy);

let installed = false;
for (const app of apps) {
	const { entries, dirs } = discoverPageIslands(benchRoot, app);
	const paths = benchPaths(benchRoot, app, PAGE_ISLAND_SUBDIR);

	// The app's last page may have just been deleted.
	if (!Object.keys(entries).length) {
		if (fs.existsSync(paths.distDir)) await clear(paths);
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

/** Drop a page build's output and its assets.json keys. */
async function clear(paths) {
	await writeIslandAssets(paths, {});
	fs.rmSync(paths.distDir, { recursive: true, force: true });
}

/** Whether assets.json still has a key pointing into a build's directory. */
function registers(paths) {
	let assets;
	try {
		assets = JSON.parse(fs.readFileSync(paths.assetsJsonPath, "utf-8"));
	} catch {
		return false;
	}
	return Object.values(assets).some((url) => url.startsWith(`${paths.urlPrefix}/`));
}
