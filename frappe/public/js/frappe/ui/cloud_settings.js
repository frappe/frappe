frappe.provide("frappe.ui");

frappe.ui.cloud_settings = {
	// Warm the module only; a pilot without it then warms the classic script instead.
	prefetch(bundle) {
		if (this._prefetched) return;
		this._prefetched = true;

		if (!bundle.module) {
			this.preload("prefetch", bundle.js);
			return;
		}
		const link = this.preload("modulepreload", bundle.module);
		link.onerror = () => this.preload("prefetch", bundle.js);
	},

	preload(rel, url) {
		const link = document.createElement("link");
		link.rel = rel;
		link.href = this.url(url);
		link.dataset.cloudSettingsBundle = "1";
		document.head.appendChild(link);
		return link;
	},

	async open(settings, options = {}) {
		let runtime;
		try {
			runtime = await this.load(settings.bundle);
		} catch (error) {
			// Pilot may be unreachable or the origin blocked; let the user retry.
			console.error("Cloud settings failed to load", error); // eslint-disable-line no-console
			frappe.show_alert({
				message: __("Couldn't open Cloud settings. Please try again."),
				indicator: "red",
			});
			return;
		}
		runtime.mount(settings, options);
	},

	// Load pilot's UI once. The ES runtime loads each panel on first use. A pilot that
	// predates it, or sends no CORS header, still serves the classic script. A failed
	// load clears the cache and busts the URLs so a later click can retry.
	load(bundle) {
		this._loaded ??= this.import_module(bundle)
			.catch((error) => {
				console.warn("Cloud settings module failed, loading the script", error); // eslint-disable-line no-console
				return this.load_script(bundle);
			})
			.catch((error) => {
				this.invalidate();
				throw error;
			});
		return this._loaded;
	},

	async import_module(bundle) {
		if (!bundle.module) throw new Error("Pilot serves no Cloud Settings module");

		const module = await import(this.url(bundle.module));
		if (typeof module.mountCloudSettings !== "function") {
			throw new Error(`${bundle.module} exports no mountCloudSettings`);
		}
		return { mount: (settings, options) => module.mountCloudSettings(settings, options) };
	},

	// The classic script is an IIFE, so no CORS is involved. It carries its own styles
	// (the dialog renders in a shadow root), so there is no stylesheet to link.
	load_script(bundle) {
		const src = this.url(bundle.js);
		return new Promise((resolve, reject) => {
			const script = document.createElement("script");
			script.src = src;
			script.dataset.cloudSettingsBundle = "1";
			script.onload = resolve;
			script.onerror = () => reject(new Error(`Failed to load ${src}`));
			document.head.appendChild(script);
		}).then(() => {
			// A 200 that never registers show() must not stick.
			if (typeof frappe.cloudSettings?.show !== "function") {
				throw new Error(`${src} did not register Cloud settings`);
			}
			return { mount: (settings, options) => frappe.cloudSettings.show(settings, options) };
		});
	},

	invalidate() {
		this._loaded = null;
		this._prefetched = false;
		this._cache_bust = Date.now();
		// Drop any partial global left by an API-less evaluation so a retry can
		// re-register cleanly.
		delete frappe.cloudSettings;
		document.querySelectorAll("[data-cloud-settings-bundle]").forEach((el) => el.remove());
	},

	url(url) {
		if (!this._cache_bust) return url;
		const sep = url.includes("?") ? "&" : "?";
		return `${url}${sep}_=${this._cache_bust}`;
	},
};
