// PostCSS plugin. A width media query becomes a container query, so an island lays
// out by its own width, not the window's: a narrow panel beside a page gets the
// narrow layout. The preset makes each island's host the container
// (`containerQueries` in ./index.js).

const WIDTH_QUERY = /^(not all and\s*)?(\((?:min|max)-width:\s*[\d.]+px\))$/;

/** @type {import('postcss').Plugin} */
const containerQueries = {
	postcssPlugin: "island-container-queries",
	AtRule: {
		media(rule) {
			const match = rule.params.match(WIDTH_QUERY);
			if (!match) return;
			rule.name = "container";
			rule.params = `${match[1] ? "not " : ""}${match[2]}`;
		},
	},
};

export default containerQueries;
