import path from "node:path";
import { fileURLToPath } from "node:url";

const flowRoot = path.dirname(fileURLToPath(import.meta.url)) + path.sep;
const SCOPE = ":host([data-flow])";
const OPEN = ":host([data-flow]";

// The framework island build gives all its islands one stylesheet, so Flow's page-wide rules (the
// tokens it tunes, `body`, `*`) would also style the chart. Each rule from Flow's own CSS applies
// under Flow's host only; island.js marks it.
function scoped(selector) {
	if (selector.startsWith(OPEN)) return selector;
	if (selector.startsWith(":host(")) return `${OPEN}${selector.slice(":host(".length)}`;
	if (selector.startsWith(":host")) return `${SCOPE}${selector.slice(":host".length)}`;
	return `${SCOPE} ${selector}`;
}

export default {
	name: "flow-scope-to-host",
	config: () => ({
		css: {
			postcss: {
				plugins: [
					{
						postcssPlugin: "flow-scope-to-host",
						// after the island preset turns `:root` and `body` into `:host`
						OnceExit(root) {
							root.walkRules((rule) => {
								if (!rule.source?.input?.file?.startsWith(flowRoot)) return;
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
