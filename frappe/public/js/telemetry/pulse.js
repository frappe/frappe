// The pulse client lives in one place — pulse's CDN — and desk loads it at
// runtime, same as frappe-ui apps. There's no bundled framework copy to keep in
// sync. Telemetry already depends on pulse being reachable (that's where events
// POST), so loading the client from there adds no new failure mode.
const DEFAULT_PULSE_CLIENT_URL = "https://pulse.m.frappe.cloud/assets/pulse/js/pulse_client.js";

class PulseProvider {
	constructor() {
		this.enabled = false;
		this.client = null;
		this.pending = [];
	}

	is_enabled() {
		return frappe.boot.telemetry_provider?.includes("pulse") && frappe.boot.enable_telemetry;
	}

	async init() {
		if (!this.is_enabled()) return;
		this.enabled = true;

		// Attach synchronously so route changes during the async client load aren't
		// missed; the captured events are buffered until the client is ready.
		this.register_pageview_handler();

		try {
			this.client = await this.load_client();
			this.client.init();
			this.flush_pending();
		} catch (error) {
			// Remote client failed to load: stop buffering and drop the provider.
			this.enabled = false;
			this.pending = [];
		}
	}

	async load_client() {
		const t = frappe.boot.telemetry || {};
		// A runtime variable (not a string literal) so the bundler leaves this as
		// a real runtime import of the remote module instead of trying to bundle it.
		const url = t.client_url || DEFAULT_PULSE_CLIENT_URL;
		// preloaded this way, the script's request has no Referer naming this site
		document.head.appendChild(
			Object.assign(document.createElement("link"), {
				rel: "modulepreload",
				href: url,
				referrerPolicy: "no-referrer",
			})
		);
		const mod = await import(url);
		return new mod.PulseClient({
			host: t.host,
			apiKey: t.key,
			site: t.site,
			enabled: t.enabled,
			// default context the client stamps onto every event
			user: t.user,
		});
	}

	flush_pending() {
		// Drain events captured during the import window.
		this.pending.forEach(([event, app, props]) => this.client.capture(event, app, props));
		this.pending = [];
	}

	register_pageview_handler() {
		const site_age = frappe.boot.telemetry_site_age;
		if (site_age && site_age > 15) {
			return;
		}

		frappe.router.on("change", () => {
			this.capture("pageview", "frappe", { route: this.scrub_route(frappe.get_route()) });
		});
	}

	// Only the view and the doctype go out. Any other segment can be a document, report,
	// dashboard or private page name.
	scrub_route(route) {
		if (!route?.length) return "";

		const [view, doctype] = route;
		const has_doctype = ["Form", "List", "Tree", "print"].includes(view);

		return route
			.map((part, i) => {
				if (i === 0 || (i === 1 && has_doctype)) return part;
				if (i === 2 && view === "List") {
					if (frappe.router.list_views.includes(String(part).toLowerCase())) return part;
				}
				// a Single's form is named after its doctype
				if (i === 2 && view === "Form" && part === doctype) return part;
				return "*";
			})
			.join("/");
	}

	capture(event, app, props) {
		if (!this.enabled) return;
		if (this.client) {
			this.client.capture(event, app, props);
		} else {
			this.pending.push([event, app, props]);
		}
	}
}

export const pulse_provider = new PulseProvider();
