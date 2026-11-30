const fs = require("fs");
const path = require("path");
const { sass, sass_options } = require("./esbuild/sass_compiler");

const output_path = process.argv[2];
const scss_content = process.argv[3].replace(/\\n/g, "\n");

function inline_css_imports(css) {
	const seen = new Set();
	const imports = [];
	const charset = css.match(/^(\uFEFF|@charset\s*"[^"]*";)/)?.[0] || "";
	const body = css
		.slice(charset.length)
		.replace(/@import\s*["']([^"']+\.css)["'];?/g, (rule, url) => {
			const file = sass_options.loadPaths
				.map((dir) => path.join(dir, url))
				.find((candidate) => fs.existsSync(candidate));
			if (!file) return rule;
			if (seen.has(file)) return "";
			seen.add(file);
			return fs.readFileSync(file, "utf8");
		})
		.replace(/@import\s*(?:url\([^)]*\)|["'][^"']*["'])[^;{}]*;/g, (rule) => {
			imports.push(rule);
			return "";
		});
	return charset + imports.join("") + body;
}

// The caller (website_theme.py) treats anything on stderr as a compile
// failure, so errors go to console.error and success prints only the path.
sass.compileStringAsync(scss_content, {
	style: "compressed",
	...sass_options,
	sourceMap: false,
})
	.then((result) => fs.promises.writeFile(output_path, inline_css_imports(result.css)))
	.then(() => console.log(output_path))
	.catch((err) => {
		console.error(err.message || err);
		process.exitCode = 1;
	});
