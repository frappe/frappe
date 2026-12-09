const fs = require("fs");
const path = require("path");

const ISLAND_FILE = /\.island\..+\.(js|css)$/;

// Folders an island build writes beside its entries, and not another build's output.
const BUILD_FOLDERS = new Set(["chunks", "assets"]);

/**
 * assets.json keys of the islands an app's island builds left in its dist.
 *
 * A cached build skips the island builds, so nothing else registers them. Each
 * build writes to its own directory, such as `island`, `island/pages` or
 * `flow`. The names follow `ui/vite/island`: `<name>.island.<hash>.js` per
 * island, and one `<app>.island.<hash>.css` that every island of the build
 * adopts.
 *
 * @param {string} dist_path  the app's `public/dist`
 * @param {string} prefix     its public URL, eg: "/assets/erpnext/dist"
 * @returns {Promise<Object<string,Object<string,string>>>}
 *          directory → (asset key → public URL), for directories with islands
 */
async function get_cached_island_assets(dist_path, prefix) {
	const islands = {};
	const walk = async (dir) => {
		const dir_path = path.join(dist_path, dir);
		const entries = fs.existsSync(dir_path)
			? await fs.promises.readdir(dir_path, { withFileTypes: true })
			: [];
		for (const entry of entries) {
			if (!entry.isDirectory() || (dir && BUILD_FOLDERS.has(entry.name))) continue;
			const sub = path.posix.join(dir, entry.name);
			const assets = await get_island_assets(
				path.join(dist_path, sub),
				path.posix.join(prefix, sub)
			);
			if (Object.keys(assets).length) islands[sub] = assets;
			await walk(sub);
		}
	};
	await walk("");
	return islands;
}

async function get_island_assets(dir_path, url_prefix) {
	const files = (await fs.promises.readdir(dir_path)).filter((file) => ISLAND_FILE.test(file));
	const url = (file) => path.posix.join(url_prefix, file);
	const css = files.find((file) => file.endsWith(".css"));

	const assets = {};
	for (const file of files.filter((file) => file.endsWith(".js"))) {
		// eg: "erpnext.project_overview.island.CEFyzp4c.js" -> "erpnext.project_overview"
		const name = file.slice(0, file.lastIndexOf(".island."));
		assets[`${name}.island.js`] = url(file);
		if (css) assets[`${name}.island.css`] = url(css);
	}
	return assets;
}

module.exports = { get_cached_island_assets };
