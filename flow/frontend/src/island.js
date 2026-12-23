import "./translateGlobal.js";
import { createWebHistory } from "vue-router";
import { mountVueIsland } from "@framework/ui/island";
import { frappeRequest, setConfig } from "frappe-ui";

import App from "./App.vue";
import { loadBoot } from "./boot.js";
import { routes } from "./router.js";
import "./index.css";

// frappe-ui's list and document resources fetch through this
setConfig("resourceFetcher", frappeRequest);

// frappe-ui's Spinner turns a custom property its CSS registers with @property, which a shadow
// root ignores; registered for the page instead, it spins. Already registered: nothing to do
try {
	CSS.registerProperty({ name: "--fui-spinner-angle", syntax: "<angle>", inherits: false, initialValue: "0deg" });
} catch {}

// props: `panel` ("desk" or "app", the page around the launcher's panel; none on /flow),
// `boot` (rendered by /flow; the panel asks for it), `path` (the route the panel opens), `asked`
// (the chat an app asked for, when that is the route), `page` and `message` (what the page around
// the chat offers it and starts it with; see chat/pageOffers.js. `page.read()` is what
// read_screen sends for the page, and `page.tools` are its own tools, each { name, description,
// parameters, run(args), label, done, icon }, with a name that starts with "page_"), and
// the listeners onClose, onNavigate(path). On /flow the routes are the
// address after /flow; in the panel they run on a memory history and the launcher keeps the
// last one for the next page. A new `path` moves an open panel to that route.
export async function mount(el, context) {
	const panel = context.props?.panel;
	// the launcher's skeleton shows until the mount resolves, so the panel loads boot first and
	// the chat draws at once; a failed load leaves App to try again and say why
	const boot = panel ? await loadBoot().catch(() => null) : context.props?.boot;
	let router;
	const island = await mountVueIsland(el, {
		...context,
		props: { ...context.props, boot },
		component: App,
		routes,
		history: panel ? null : createWebHistory("/flow"),
		configure(app) {
			if (!panel) return;
			router = app.config.globalProperties.$router;
			router.replace(context.props.path || "/");
			router.afterEach((to) => context.props.onNavigate?.(to.fullPath));
		},
	});
	// Flow's rules in the stylesheet it shares with the framework's other islands apply under this
	island.shadow_root.host.setAttribute("data-flow", "");
	island.shadow_root.host.toggleAttribute("data-panel", Boolean(panel));
	if (!panel) return island;
	const update = island.update;
	return {
		...island,
		update(next) {
			update(next);
			if (next.path && next.path !== router.currentRoute.value.fullPath) router.replace(next.path);
		},
	};
}
