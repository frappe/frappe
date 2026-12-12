import assert from "node:assert/strict";
import test from "node:test";

import { JSDOM } from "jsdom";

const dom = new JSDOM("<body></body>", { url: "http://localhost/flow/s/S1" });
for (const name of ["window", "document", "location", "history"]) globalThis[name] = dom.window[name];

const { island, loadModule, transport } = await import("./helpers/components.js");
const { mount } = await loadModule("island.js");
const { hostMode } = await loadModule("panel.js");
// how the chat the island mounted last is hosted, as App reads it from the island's props
const mode = () => hostMode(last().options.props);

// an element the island mounts into; it records the marks put on it
const target = () => {
	const marks = {};
	return {
		marks,
		setAttribute: (name) => (marks[name] = true),
		toggleAttribute: (name, on) => (marks[name] = on),
	};
};
const last = () => island.mounts.at(-1);

test("in a page's panel the island loads boot before it mounts, opens the saved route on a memory history and reports each route", async () => {
	transport.answers["frappe.flow.api.boot"] = { user: "riya@example.com" };
	transport.calls.length = 0;
	const routes = [];
	const el = target();
	await mount(el, {
		props: { panel: "desk", path: "/s/S2", onNavigate: (path) => routes.push(path) },
	});
	const { options, router } = last();
	assert.equal(mode().inPanel, true);
	assert.equal(mode().panelHost, "desk");
	assert.deepEqual(transport.calls.map(([method]) => method), ["frappe.flow.api.boot"]);
	assert.equal(options.props.boot.user, "riya@example.com");
	assert.equal(options.history, null);
	assert.equal(el.marks["data-panel"], true);
	// the stylesheet's Flow rules apply under this mark
	assert.equal(el.marks["data-flow"], true);
	await router.isReady();
	assert.equal(router.currentRoute.value.fullPath, "/s/S2");
	await router.push("/s/S3");
	assert.deepEqual(routes.slice(-1), ["/s/S3"]);
	// the address bar is the page's
	assert.equal(location.pathname, "/flow/s/S1");
});

test("a new path moves an open panel to that route, and the same path leaves it be", async () => {
	transport.answers["frappe.flow.api.boot"] = { user: "riya@example.com" };
	const routes = [];
	const panelIsland = await mount(target(), {
		props: { panel: "app", path: "/s/S2", onNavigate: (path) => routes.push(path) },
	});
	const { router } = last();
	await router.isReady();
	panelIsland.update({ path: "/s/S4", asked: "S4" });
	await new Promise((resolve) => setTimeout(resolve));
	assert.equal(router.currentRoute.value.fullPath, "/s/S4");
	assert.deepEqual(routes.slice(-1), ["/s/S4"]);
	const count = routes.length;
	panelIsland.update({ path: "/s/S4" });
	panelIsland.update({ title: "no path" });
	await new Promise((resolve) => setTimeout(resolve));
	assert.equal(routes.length, count);
});

test("a panel whose boot fails mounts without it, leaving App to try again and say why", async () => {
	transport.answers["frappe.flow.api.boot"] = () => {
		throw new Error("down");
	};
	await mount(target(), { props: { panel: "app" } });
	assert.equal(last().options.props.boot, null);
	assert.equal(mode().panelHost, "app");
});

test("/flow mounts the island on the address, with the boot it rendered", async () => {
	transport.calls.length = 0;
	const el = target();
	await mount(el, { props: { boot: { user: "sam@example.com" } } });
	const { options, router } = last();
	assert.equal(mode().inPanel, false);
	assert.equal(mode().ownsWindow, true);
	assert.deepEqual(transport.calls, []);
	assert.equal(options.props.boot.user, "sam@example.com");
	assert.equal(el.marks["data-panel"], false);
	assert.equal(el.marks["data-flow"], true);
	await router.push("/s/S9");
	assert.equal(location.pathname, "/flow/s/S9");
});
