const fs = require("fs");
const path = require("path");

const ISLAND_FILE = /\.island\..+\.(js|css)$/;

/**
 * assets.json keys of the islands an app's island build left in its dist.
 *
 * A cached build skips the island build, so nothing else registers them. The
 * names follow `ui/vite/island`: `<name>.island.<hash>.js` per island, and one
 * `<app>.island.<hash>.css` that every island of the app adopts.
 *
 * @param {string} dist_path  the app's `public/dist`
 * @param {string} prefix     its public URL, eg: "/assets/erpnext/dist"
 * @returns {Promise<Object<string,string>>}  asset key → public URL
 */
async function get_cached_island_assets(dist_path, prefix) {
	const island_path = path.join(dist_path, "island");
	const files = fs.existsSync(island_path)
		? (await fs.promises.readdir(island_path)).filter((file) => ISLAND_FILE.test(file))
		: [];
	const url = (file) => path.posix.join(prefix, "island", file);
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
