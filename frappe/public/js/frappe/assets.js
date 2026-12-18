// Copyright (c) 2015, Frappe Technologies Pvt. Ltd. and Contributors
// MIT License. See license.txt

// library to mange assets (js, css, models, html) etc in the app.
// will try and get from localStorage if latest are available
// depends on frappe.versions to manage versioning

frappe.require = function (items, callback) {
	if (typeof items === "string") {
		items = [items];
	}
	if (items.includes("layout_builder.bundle.js")) {
		items = [...items, "/assets/frappe/js/layout_builder/layout_builder.css"];
	}
	items = items.map((item) => frappe.assets.bundled_asset(item));

	return new Promise((resolve) => {
		frappe.assets.execute(items, () => {
			resolve();
			callback && callback();
		});
	});
};

class AssetManager {
	constructor() {
		this._executed = [];
		this._loading = {};
		this._handlers = {
			js: (url) => {
				return new Promise((resolve) => {
					const script = document.createElement("script");
					script.type = "text/javascript";
					script.src = url;
					script.onload = resolve;
					// for backward compatibility, resolve even on error
					script.onerror = () => resolve(false);
					document.head.appendChild(script);
				});
			},
			css: (url) => {
				return new Promise((resolve) => {
					const link = document.createElement("link");
					link.type = "text/css";
					link.rel = "stylesheet";
					link.href = url;
					link.onload = resolve;
					// for backward compatibility, resolve even on error
					link.onerror = () => resolve(false);
					document.head.appendChild(link);
				});
			},
		};
	}
	check() {
		// if version is different then clear localstorage
		if (window._version_number != localStorage.getItem("_version_number")) {
			this.clear_local_storage();
			console.log("Cleared App Cache.");
		}

		if (localStorage._last_load) {
			let not_updated_since = new Date() - new Date(localStorage._last_load);
			// Evict cache every 2 days
			// Evict cache if page is reloaded within 10 seconds. Which could be user trying to
			// refresh if things feel broken.
			if ((not_updated_since < 5000 && is_reload()) || not_updated_since > 2 * 86400000) {
				this.clear_local_storage();
			}
		} else {
			this.clear_local_storage();
		}

		this.init_local_storage();
	}

	init_local_storage() {
		localStorage._last_load = new Date();
		localStorage._version_number = window._version_number;
		if (frappe.boot) localStorage.metadata_version = frappe.boot.metadata_version;
	}

	clear_local_storage() {
		["_last_load", "_version_number", "metadata_version", "page_info", "last_visited"].forEach(
			(key) => localStorage.removeItem(key)
		);

		// clear assets
		for (let key in localStorage) {
			if (key.startsWith("_page:") || key.startsWith("_doctype:")) {
				localStorage.removeItem(key);
			}
		}
		console.log("localStorage cleared");
	}

	load_asset(path, url) {
		if (this._executed.includes(path)) {
			return Promise.resolve();
		}

		const modules = frappe.boot?.desk_source_modules;
		const handler =
			modules && Object.hasOwn(modules, path)
				? () => this.load_module(path, modules[path])
				: this._handlers[this.extn(path)];
		this._loading[path] ??= handler(url)
			.then((loaded) => {
				if (loaded !== false) this._executed.push(path);
			})
			.finally(() => delete this._loading[path]);
		return this._loading[path];
	}

	async load_module(path, source) {
		if (path === "text_editor.bundle.js") {
			for (const file of ["quill/dist/quill.js", "quill-magic-url/dist/index.js"]) {
				const src = "/assets/frappe/node_modules/" + file;
				await this.load_asset(src, src);
			}
		}
		try {
			await import(source);
		} catch (error) {
			// Match the classic script handler so a failed request never leaves Desk frozen.
			console.error(error);
			return false;
		}
	}

	execute(items, callback) {
		// this is virtual page load, only get the the source
		let me = this;

		const version_string =
			frappe.boot.developer_mode || window.dev_server ? Date.now() : window._version_number;

		let load_promises = items.map((path) => {
			let url = new URL(path, window.location.origin);

			// Add the version to the URL to bust the cache for non-bundled assets
			if (
				url.hostname === window.location.hostname &&
				!path.includes(".bundle.") &&
				!url.searchParams.get("v")
			) {
				url.searchParams.append("v", version_string);
			}

			return me.load_asset(path, url.toString());
		});

		frappe.dom.freeze();
		Promise.all(load_promises).then(() => {
			frappe.dom.unfreeze();
			callback?.();
		});
	}

	extn(src) {
		if (src.indexOf("?") != -1) {
			src = src.split("?").slice(-1)[0];
		}
		return src.split(".").slice(-1)[0];
	}

	bundled_asset(path, is_rtl = null) {
		if (Object.hasOwn(frappe.boot?.desk_source_modules || {}, path)) return path;
		if (!path.startsWith("/assets") && path.includes(".bundle.")) {
			if (path.endsWith(".css") && is_rtl) {
				path = `rtl_${path}`;
			}
			path = frappe.boot.assets_json[path] || path;
			return path;
		}
		return path;
	}
}

function is_reload() {
	try {
		return window.performance
			?.getEntriesByType("navigation")
			.map((nav) => nav.type)
			.includes("reload");
	} catch (e) {
		// Safari probably
		return true;
	}
}

frappe.assets = new AssetManager();

// The classic script loader handles concurrent requests and retries after failure.
async function load_desk_library(name, global) {
	const src = frappe.boot?.lazy_desk_scripts?.[name];
	if (src && !window[global]) {
		await frappe.assets.load_asset(
			src,
			src + "?v=" + encodeURIComponent(window._version_number)
		);
		if (!window[global]) throw new Error("Failed to load " + name);
	}
	return window[global];
}

frappe.require_datatable = async function () {
	frappe.DataTable ||= await load_desk_library("frappe-datatable", "DataTable");
	return frappe.DataTable;
};

frappe.require_markdown = () => load_desk_library("showdown", "showdown");
