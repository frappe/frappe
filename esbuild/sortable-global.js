module.exports = {
	name: "frappe-sortable-global",
	setup(build) {
		build.onResolve({ filter: /^sortablejs$/ }, (args) => {
			if (args.importer.endsWith("libs.bundle.js")) return;
			return { path: "sortablejs", namespace: "frappe-sortable-global" };
		});
		build.onLoad({ filter: /.*/, namespace: "frappe-sortable-global" }, () => ({
			contents: "module.exports = window.Sortable;",
			loader: "js",
		}));
	},
};
