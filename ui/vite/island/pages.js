// Page islands: what the framework build compiles, and how it names it.
//
// A `Page` of type "Frappe UI" is drawn by an island whose source sits beside
// the page's own json, in the app's python tree:
//
//     apps/<app>/<app>/<module>/page/<page>/<page>.json
//     apps/<app>/<app>/<module>/page/<page>/<page>.island.js
//     apps/<app>/<app>/<module>/page/<page>/<page>.vue
//
// Discovery reads the json rather than guessing from the folder. The folder is
// the scrubbed page name, `sales_dashboard`, and scrubbing is not reversible:
// the page could be `sales-dashboard` or `sales_dashboard`. The json carries
// the name the route uses, and the type that says the page is an island's.
//
// The name derived here has to equal `page_island_name` in
// frappe/utils/island.py. The build and the registry never meet, and a name
// they disagree on shows the reader an empty page with nothing to explain it.

import fs from "node:fs";
import path from "node:path";

/** The `Page.type` that means "an island draws this page". */
export const PAGE_ISLAND_TYPE = "Frappe UI";

/** Sits between the app and the page name. See frappe/utils/island.py. */
export const PAGE_ISLAND_INFIX = "page";

/**
 * The output directory, under the app's dist. An app's page islands and its own
 * islands are two builds, and a build owns the files directly in its directory,
 * so the page build gets a folder of its own inside the islands' one.
 */
export const PAGE_ISLAND_SUBDIR = "island/pages";

/** Where the one bench-wide page build wrote every app's pages, before each app had its own. */
export const LEGACY_PAGE_ISLAND_SUBDIR = "page-island";

/** The one name a page island is known by, on both sides of the build. */
export function pageIslandName(app, page) {
	return `${app}.${PAGE_ISLAND_INFIX}.${page}`;
}

/**
 * Every Frappe UI page of one app.
 *
 * @param {string} benchRoot   the directory holding `apps/` and `sites/`
 * @param {string} app         the app's name
 * @returns {{entries: Object<string,string>, dirs: string[]}}
 *          entry name -> entry file, and the page folders they came from
 */
export function discoverPageIslands(benchRoot, app) {
	const entries = {};
	const dirs = [];

	for (const page of appPages(path.join(benchRoot, "apps", app, app))) {
		const name = pageIslandName(app, page.name);
		if (entries[name])
			throw new Error(
				`island: two pages both claim "${name}":\n  ${path.dirname(entries[name])}\n  ${
					page.dir
				}\n` + "Rename one of the pages."
			);
		entries[name] = page.entry;
		dirs.push(page.dir);
	}

	return { entries, dirs };
}

/** The Frappe UI pages of one app, found by walking its module folders. */
function appPages(appPath) {
	const pages = [];

	for (const module of subdirectories(appPath)) {
		const pageRoot = path.join(module, "page");
		if (!isDirectory(pageRoot)) continue;

		for (const dir of subdirectories(pageRoot)) {
			const page = readPage(dir);
			if (page) pages.push(page);
		}
	}

	return pages;
}

/**
 * One page folder, if a Frappe UI page lives in it.
 *
 * A page of any other type is not this build's, and a folder with no json at
 * all is not a page. Neither is a page that names an island, which the app's own
 * build registers.
 *
 * A Frappe UI page with no entry beside it is an error: the page is registered
 * and its route would show an unbuilt island.
 */
function readPage(dir) {
	const base = path.basename(dir);
	const json = path.join(dir, `${base}.json`);
	if (!fs.existsSync(json)) return null;

	let doc;
	try {
		doc = JSON.parse(fs.readFileSync(json, "utf-8"));
	} catch (error) {
		throw new Error(`island: ${json} is not readable json: ${error.message}`);
	}

	if (doc.doctype !== "Page" || doc.type !== PAGE_ISLAND_TYPE) return null;

	// The page names an island the app builds itself. There is no source here.
	if (doc.island) return null;

	const entry = path.join(dir, `${base}.island.js`);
	if (!fs.existsSync(entry))
		throw new Error(
			`island: the page "${doc.name}" is a ${PAGE_ISLAND_TYPE} page, but ` +
				`${base}.island.js is not beside its json in ${dir}. Save the ` +
				"Page again to write the starter files."
		);

	return { name: doc.name, dir, entry };
}

function subdirectories(dir) {
	if (!isDirectory(dir)) return [];
	return fs
		.readdirSync(dir, { withFileTypes: true })
		.filter((entry) => entry.isDirectory() && !entry.name.startsWith("."))
		.map((entry) => path.join(dir, entry.name));
}

function isDirectory(dir) {
	return fs.existsSync(dir) && fs.statSync(dir).isDirectory();
}
