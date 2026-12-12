// Vite plugin. A build's islands share one stylesheet (decision 0004), so an island
// whose CSS styles the whole window (tokens on `:root`, `body`, `*`) would style
// the others too. Each rule from the CSS files under `dir` applies only under a
// host carrying `attribute`, which that island's entry sets.

import path from "node:path";

export default function scopeToHost(dir, attribute) {
	const root = path.resolve(dir) + path.sep;
	const scope = `:host([${attribute}])`;
	const open = scope.slice(0, -1);
	const scoped = (selector) => {
		if (selector.startsWith(open)) return selector;
		if (selector.startsWith(":host(")) return `${open}${selector.slice(":host(".length)}`;
		if (selector.startsWith(":host")) return `${scope}${selector.slice(":host".length)}`;
		return `${scope} ${selector}`;
	};
	return {
		name: "island-scope-to-host",
		config: () => ({
			css: {
				postcss: {
					plugins: [
						{
							postcssPlugin: "island-scope-to-host",
							// after the preset turns `:root` and `body` into `:host`
							OnceExit(css) {
								css.walkRules((rule) => {
									if (!rule.source?.input?.file?.startsWith(root)) return;
									if (/keyframes$/.test(rule.parent?.name ?? "")) return;
									rule.selectors = rule.selectors.map(scoped);
								});
							},
						},
					],
				},
			},
		}),
	};
}
