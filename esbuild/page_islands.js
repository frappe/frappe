const path = require("path");

const FRAPPE_PATH = path.resolve(__dirname, "..");
const SCRIPT = path.join(FRAPPE_PATH, "ui", "vite", "island", "build-pages.js");

/**
 * Build the Frappe UI pages of the apps, each app into its own `dist/island/pages/`.
 * A page island is additive, and an unbuilt one says so on its own page, so a
 * failure warns and the build goes on.
 *
 * @param {string[]} apps
 * @param {Object} options
 * @param {boolean} options.production
 * @param {(command: string, cwd: string) => Promise<void>} options.run  rejects when the command fails
 * @param {(message: string, error: Error) => void} options.warn
 * @returns {Promise<boolean>}  whether the build passed
 */
async function build_page_islands(apps, { production, run, warn }) {
	const command = `node "${SCRIPT}" --apps ${apps.join(",")}${
		production ? " --production" : ""
	}`;
	try {
		await run(command, FRAPPE_PATH);
		return true;
	} catch (error) {
		warn(
			`The page-island build failed (${command}). ` +
				"Every Frappe UI page shows its unbuilt state until this passes.",
			error
		);
		return false;
	}
}

/**
 * Drop what the bench-wide page build left in framework's dist. Its keys would claim the
 * names of the pages each app now builds itself. Remove after version 17
 */
async function retire_legacy_page_islands(bench_path) {
	const { benchPaths, retireIslandBuild } = await import("../ui/vite/island/assets.js");
	const { LEGACY_PAGE_ISLAND_SUBDIR } = await import("../ui/vite/island/pages.js");
	return retireIslandBuild(benchPaths(bench_path, "frappe", LEGACY_PAGE_ISLAND_SUBDIR));
}

module.exports = { build_page_islands, retire_legacy_page_islands };
