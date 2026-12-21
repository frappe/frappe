// The pulse client lives in one place — pulse's CDN — and desk loads it at
// runtime, same as frappe-ui apps. There's no bundled framework copy to keep in
// sync. Telemetry already depends on pulse being reachable (that's where events
// POST), so loading the client from there adds no new failure mode.
// what a name becomes unless a public app ships it
const CUSTOM = "custom";
// names the framework gives events that are not an app's, and the events it sends for any app
// and the properties they have (the same as in pulse/names.py; the server's heartbeat and
// document events are not sent from the browser)
const PSEUDO_APPS = ["frappe_onboarding", "frappe_ui_tours", "setup"];
const OWN_EVENTS = { pageview: ["route"] };
// the views whose second route segment names a record, and the kind of record
const SECOND_SEGMENT = {
	Form: "doctypes",
	List: "doctypes",
	Tree: "doctypes",
	print: "doctypes",
	"query-report": "reports",
	"dashboard-view": "dashboards",
	Workspaces: "workspaces",
};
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
			const route = frappe.get_route();
			this.public_names().then((names) => {
				this.capture("pageview", "frappe", { route: this.scrub_route(route, names) });
			});
		});
	}

	// What the site's public apps ship: a name outside it goes as `custom`. Asked for once and
	// only when an event needs it, so Desk's boot does not carry it. If it cannot be had,
	// everything is `custom`.
	public_names() {
		this.names_promise ||= frappe
			.call({
				type: "GET",
				method: "frappe.utils.telemetry.pulse.client.public_names",
				silent: true,
			})
			.then((r) => r.message || {})
			.catch(() => ({}))
			.then((names) => {
				const sets = {};
				for (const [kind, list] of Object.entries(names)) sets[kind] = new Set(list);
				return sets;
			});
		return this.names_promise;
	}

	pick_app(names, app) {
		return app && PSEUDO_APPS.includes(app) ? app : this.pick(names, "apps", app);
	}

	// for an app that is not public: only the properties the framework's own event has
	own_props(event, props) {
		const own = {};
		for (const key of OWN_EVENTS[event]) if (props && key in props) own[key] = props[key];
		if ("route" in own) own.route = CUSTOM;
		return own;
	}

	pick(names, kind, name) {
		return names[kind]?.has(name) ? name : CUSTOM;
	}

	// Only the view and the names a public app ships go out. Any other segment can be a
	// document, a saved report or a private page.
	scrub_route(route, names) {
		if (!route?.length) return "";

		const [view, name] = route;

		return route
			.map((part, i) => {
				if (i === 0) {
					if (!part || part === "home" || view in SECOND_SEGMENT) return part;
					// a page or a workspace
					return names.pages?.has(part) || names.workspaces?.has(part) ? part : CUSTOM;
				}
				if (i === 1 && view in SECOND_SEGMENT)
					return this.pick(names, SECOND_SEGMENT[view], part);
				if (i === 2 && view === "List") {
					if (frappe.router.list_views.includes(String(part).toLowerCase())) return part;
				}
				// a Single's form is named after its doctype
				if (i === 2 && view === "Form" && part === name) {
					return this.pick(names, "doctypes", part);
				}
				return "*";
			})
			.join("/");
	}

	// The names in properties go through the same check as the server's: a doctype or app only
	// this site has is `custom`.
	scrub_props(props, names) {
		if (!props) return props;

		const scrubbed = { ...props };
		if ("doctype" in scrubbed)
			scrubbed.doctype = this.pick(names, "doctypes", scrubbed.doctype);
		if ("app" in scrubbed) scrubbed.app = this.pick(names, "apps", scrubbed.app);
		if (Array.isArray(scrubbed.apps)) {
			scrubbed.apps = scrubbed.apps.map((app) => this.pick(names, "apps", app));
		}
		return scrubbed;
	}

	capture(event, app, props) {
		if (!this.enabled) return;

		// in the order the events happened: the names are one promise
		this.public_names().then((names) => {
			app = this.pick_app(names, app);
			// an app that is not public sends only the events the framework does
			if (app === CUSTOM) {
				if (!(event in OWN_EVENTS)) return;
				props = this.own_props(event, props);
			}

			props = this.scrub_props(props, names);
			if (this.client) {
				this.client.capture(event, app, props);
			} else {
				this.pending.push([event, app, props]);
			}
		});
	}
}

export const pulse_provider = new PulseProvider();
