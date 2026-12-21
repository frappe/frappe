// What Tailwind scans: the source files the bundle is made of.
//
// The island's stylesheet is the only one inside its shadow root, so it has to
// carry a rule for every class the bundle applies, the app's own and
// frappe-ui's alike. Both are modules of the same build, so both are here.
// ../../island/decisions/0003-tailwind-scans-the-module-list-not-a-glob.md

import fs from "node:fs";
import path from "node:path";

/**
 * Extensions that can hold a class usage, and so are worth a scan.
 *
 * A stylesheet in the graph defines rules rather than uses them, and an imported
 * `.json` or image is data. Scanning those finds nothing.
 */
const SCANNED = new Set([".vue", ".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".html"]);

const NODE_MODULES = `${path.sep}node_modules${path.sep}`;

/**
 * The source files a bundle was built from, for Tailwind to scan.
 *
 * The list is what the bundle is made of, so it cannot drift from the bundle.
 * It leaves out an installed package that ships no `.vue` file into the bundle:
 * Vue itself, reka-ui, `@vueuse/core`, dayjs and the like. Such a package is
 * compiled JS that renders no class of its own. Scanning it is most of the
 * scan's time, and all it adds is rules for words such as `sticky` that only
 * read like classes. frappe-ui ships its components as `.vue`, so all of its
 * modules stay, `.ts` helpers included.
 *
 * @param {Iterable<string>} modules  module ids from the bundle
 * @returns {string[]}  absolute paths, sorted
 */
export function bundleSources(modules) {
	const sources = new Set();
	for (const id of modules) {
		const file = sourceFile(id);
		if (file) sources.add(file);
	}

	const styled = new Set();
	for (const file of sources) if (file.endsWith(".vue")) styled.add(installedPackage(file));

	return [...sources]
		.filter((file) => {
			const owner = installedPackage(file);
			return !owner || styled.has(owner);
		})
		.sort();
}

/**
 * A real source file, or null for anything that cannot hold a class literal.
 *
 * Vite ids carry a query (`Button.vue?vue&type=script`), and virtual modules
 * start with a NUL. Paths are real paths, or a file reached through a symlink
 * would be listed twice. Rollup already reports real paths.
 */
function sourceFile(id) {
	if (!id || id.startsWith("\0")) return null;

	const candidate = path.resolve(id.split("?")[0]);
	if (!SCANNED.has(path.extname(candidate))) return null;
	if (!fs.existsSync(candidate)) return null;

	return fs.realpathSync(candidate);
}

/** The installed package folder a file sits in, or null for a file of the app's own. */
function installedPackage(file) {
	const index = file.lastIndexOf(NODE_MODULES);
	if (index === -1) return null;

	const start = index + NODE_MODULES.length;
	const parts = file.slice(start).split(path.sep);
	const name = parts[0].startsWith("@") ? parts.slice(0, 2).join(path.sep) : parts[0];
	return file.slice(0, start) + name;
}
