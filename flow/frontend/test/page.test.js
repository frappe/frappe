import assert from "node:assert/strict";
import test from "node:test";

import { JSDOM } from "jsdom";

// Vue's DOM runtime captures document at import time.
const dom = new JSDOM("<body></body>", { url: "http://localhost/flow", pretendToBeVisual: true });
const globals = [
	"window",
	"document",
	"location",
	"history",
	"localStorage",
	"requestAnimationFrame",
	"cancelAnimationFrame",
];
const types = ["Document", "Element", "SVGElement", "HTMLElement", "Node", "Event", "CustomEvent"];
for (const name of [...globals, ...types]) {
	globalThis[name] = dom.window[name];
}
dom.window.HTMLElement.prototype.scrollIntoView = () => {};
// jsdom lays nothing out: the page keeps the window's width
globalThis.ResizeObserver = class {
	observe() {}
	disconnect() {}
};
// jsdom has no matchMedia: the page mounts at desktop width
dom.window.matchMedia = (query) => ({
	matches: query === "(min-width: 768px)",
	addEventListener() {},
});
const { createApp, h, nextTick, reactive, ref } = await import("vue");
const { createRouter, createWebHistory } = await import("vue-router");
const { routes } = await import("../src/router.js");
// as the island on /flow runs them
const router = createRouter({ history: createWebHistory("/flow"), routes });
const { coreDialog, loadComponent, loadModule, transport } = await import("./helpers/components.js");
// the copy the compiled components import
const { hostMode } = await loadModule("panel.js");
const FlowPage = await loadComponent("chat/FlowPage.vue");
const ShareChat = await loadComponent("chat/ShareChat.vue");
const SetupPanel = await loadComponent("@framework/ui/components/FlowSettings/SetupPanel.vue");

const boot = {
	csrf_token: "token",
	site_name: "flowtest",
	socketio_port: 9000,
	user: { name: "tester@example.com", email: "tester@example.com", full_name: "Tester" },
	permissions: {},
	models: [
		{
			name: "Sonnet",
			model_id: "anthropic/claude-sonnet-4-6",
			provider: "anthropic",
			context_window: 200000,
		},
	],
	agents: [
		{ name: "flow", title: "Flow", model: "Sonnet" },
		{ name: "reviewer", title: "Reviewer", model: "Opus" },
	],
	default_agent: "flow",
};
const session = {
	name: "S1",
	title: null,
	owner: "tester@example.com",
	owner_name: "Tester",
	agent: "reviewer",
	model: "Sonnet",
	approval_mode: "Ask",
	runs: [],
};
Object.assign(transport.answers, {
	"frappe.flow.api.boot": boot,
	"frappe.flow.api.list_sessions": [],
	"frappe.flow.api.create_session": session,
	"frappe.flow.api.session": session,
	"frappe.flow.api.entries": { entries: [], latest_seq: 0, preview: [] },
	"frappe.flow.api.run": { status: "running" },
	"frappe.flow.api.skills": { skills: [] },
	"frappe.client.get_list": [],
});

const called = (method) => transport.calls.some(([name]) => name === method);
const args = (method) => transport.calls.find(([name]) => name === method)[1];
const chatMenu = (el) => el.querySelector("header button[title='Chat options']");
const menuItems = (el) =>
	[...el.querySelectorAll("header [role=menuitem]")].map((item) => item.textContent);
async function until(check) {
	for (let attempt = 0; attempt < 100; attempt++) {
		if (check()) return;
		await new Promise((resolve) => setTimeout(resolve, 5));
	}
	throw new Error("timed out");
}

const ann = { name: "u-ann", email: "ann@example.com", full_name: "Ann", user_image: null };
const bob = { name: "u-bob", email: "bob@example.com", full_name: "Bob", user_image: null };
// `mode` is how the chat is hosted, as App gives it; none is the /flow page
function mountPage(t, props = { boot }, mode = null) {
	const el = document.createElement("div");
	document.body.append(el);
	const app = createApp(FlowPage, props).use(router);
	if (mode) app.provide("flowMode", mode);
	app.mount(el);
	t.after(() => {
		app.unmount();
		el.remove();
	});
	return el;
}

// the share dialog on its own, for chat S1 unless the test passes the chat's state
function shareDialog(t, client, { state, page = { boot } } = {}) {
	const el = document.createElement("div");
	document.body.append(el);
	const app = createApp(ShareChat).use(router);
	app.provide("flow", {
		state: state ?? reactive({ sessionId: "S1", session: { title: "Q3 plan" } }),
		client,
	});
	app.provide("flowPage", { state: page });
	const vm = app.mount(el);
	t.after(() => {
		app.unmount();
		el.remove();
	});
	return { el, vm };
}

test("a new chat's agent and its skills are picked from their own buttons beside the composer's +, the box naming the agent; the chat starts with it, its header names it, and the + then holds skills", async (t) => {
	const skillsAnswer = transport.answers["frappe.flow.api.skills"];
	transport.answers["frappe.flow.api.skills"] = ({ agent }) => ({
		skills: agent === "reviewer" ? [{ name: "review", description: "Reviews a change" }] : [],
	});
	t.after(() => (transport.answers["frappe.flow.api.skills"] = skillsAnswer));
	t.after(() => localStorage.removeItem("flow.page.tester@example.com.agent"));
	await router.replace("/");
	const el = mountPage(t, {
		boot: { ...boot, permissions: { "Flow Skill": ["read", "create"] } },
	});
	await until(() => called("frappe.flow.api.list_sessions"));
	await nextTick();
	assert.ok(!called("frappe.flow.api.boot"), "the page's own boot serves the first load");

	assert.ok(el.querySelector("main [data-stub=BrandMark]"));
	assert.ok(!el.textContent.includes("What can I help you with?"));
	assert.equal(el.querySelector("textarea").placeholder, "Ask Flow…");
	const box = el.querySelector("fieldset");
	// a started chat's + menu: attach, then skills
	const plus = (root = el) => root.querySelector("fieldset button[aria-label='Add']");
	// a new chat's own buttons beside the +: its agent and its skills, each opening its list
	const picker = (label, root = el) => root.querySelector(`fieldset button[aria-label^='${label}']`);
	// a list's panel, drawn or stubbed
	const list = (title, root = el) =>
		root.querySelector(
			`section[aria-label='${title}'], [data-stub=PalettePanel][title='${title}']`
		);
	const menuRows = (root = el) => [
		...(list("Add", root)?.querySelectorAll("[data-palette-item]") ?? []),
	];
	const listRows = (title, root = el) => [
		...(list(title, root)?.querySelectorAll("[data-palette-item]") ?? []),
	];
	async function open(label, root = el) {
		picker(label, root).click();
		await nextTick();
		await nextTick();
	}
	// a new chat's + attaches straight away: its agent and skills have their own buttons
	assert.equal(plus(), null);
	assert.ok(box.querySelector("button[aria-label='Attach files']"));
	assert.ok(picker("Agent: Flow"));
	assert.ok(picker("Skills"));
	assert.ok(box.querySelector("button[title^='Sonnet']"), "a new chat shows its agent's model");
	// for an agent without skills, their list says so and offers to add one, with nothing to
	// search yet
	const skillNames = () =>
		listRows("Skills").map((row) =>
			(row.querySelector("span:not([aria-hidden])") ?? row).textContent.trim()
		);
	await open("Skills");
	assert.match(list("Skills").textContent, /No skills/);
	assert.deepEqual(skillNames(), ["Add a skill"]);
	assert.equal(list("Skills").querySelector("input"), null);
	// adding one opens settings on a blank skill: the menu closes, the chat stays where it is
	listRows("Skills")[0].click();
	await nextTick();
	assert.equal(list("Skills"), null);
	assert.equal(list("Add"), null);
	assert.equal(router.currentRoute.value.fullPath, "/");

	// found by its search; the box then names the agent picked
	const rows = () =>
		listRows("Agent").map((row) => [row.textContent.trim(), row.getAttribute("aria-current")]);
	await open("Agent");
	assert.equal(document.activeElement.placeholder, "Search agents…");
	assert.deepEqual(rows(), [
		["Flow", "true"],
		["Reviewer", null],
	]);
	const field = list("Agent").querySelector("input");
	field.value = "rev";
	field.dispatchEvent(new Event("input"));
	await nextTick();
	assert.deepEqual(rows(), [["Reviewer", null]]);
	listRows("Agent")[0].click();
	await nextTick();
	assert.equal(list("Agent"), null);
	assert.equal(el.querySelector("textarea").placeholder, "Ask Reviewer…");
	assert.ok(box.querySelector("button[title^='Opus']"), "and the model follows the agent");
	// the skills a new chat may start follow the agent; one picked from their list starts the draft
	await until(() =>
		transport.calls.some(([name, a]) => name === "frappe.flow.api.skills" && a.agent === "reviewer")
	);
	await new Promise((resolve) => setTimeout(resolve));
	await open("Skills");
	assert.equal(document.activeElement.placeholder, "Search skills…");
	assert.deepEqual(
		[...listRows("Skills")[0].querySelectorAll("span")].map((span) => span.textContent.trim()),
		["review", "Reviews a change"]
	);
	const skillField = list("Skills").querySelector("input");
	skillField.value = "nothing like it";
	skillField.dispatchEvent(new Event("input"));
	await nextTick();
	assert.deepEqual(skillNames(), ["Add a skill"], "a search that finds none offers to add one");
	skillField.value = "change";
	skillField.dispatchEvent(new Event("input"));
	await nextTick();
	assert.deepEqual(skillNames(), ["review"], "found by its description too, and no row to add");
	listRows("Skills")[0].click();
	await nextTick();
	assert.equal(list("Skills"), null);
	assert.equal(el.querySelector("textarea").value, "/skill:review ");

	// a reload keeps the agent, and a model picked for it that the user may still use; another
	// agent then starts on its own model, even one that shares the first's
	const prefs = "flow.page.tester@example.com.prefs";
	const saved = localStorage.getItem(prefs);
	localStorage.setItem(prefs, JSON.stringify({ ...JSON.parse(saved), lastModel: "Sonnet" }));
	const writer = { name: "writer", title: "Writer", model: "Opus" };
	const reloaded = document.createElement("div");
	const again = createApp(FlowPage, { boot: { ...boot, agents: [...boot.agents, writer] } });
	again.use(router).mount(reloaded);
	await until(() => picker("Agent", reloaded));
	assert.equal(reloaded.querySelector("textarea").placeholder, "Ask Reviewer…");
	assert.ok(reloaded.querySelector("fieldset button[title^='Sonnet']"));
	await open("Agent", reloaded);
	listRows("Agent", reloaded)
		.find((row) => row.textContent.includes("Writer"))
		.click();
	await nextTick();
	assert.ok(reloaded.querySelector("fieldset button[title^='Opus']"));
	again.unmount();
	localStorage.setItem(prefs, saved);

	// the /agents command opens the composer's own list of them
	const textarea = el.querySelector("textarea");
	textarea.value = "/agents";
	textarea.dispatchEvent(new Event("input"));
	await nextTick();
	const items = () => [...el.querySelectorAll("[data-palette-item]")];
	assert.ok(items()[0].textContent.includes("Agent"));
	items()[0].click();
	await nextTick();
	assert.deepEqual(
		items().map((row) => row.textContent.trim()),
		["Flow", "Reviewer"]
	);
	assert.equal(items()[1].getAttribute("aria-current"), "true");
	items()[1].click();
	await nextTick();

	textarea.value = "hi";
	textarea.dispatchEvent(new Event("input"));
	await nextTick();
	el.querySelector("button[aria-label='Send']").click();
	await until(() => called("frappe.flow.api.run"));
	// a model outside the user's list is left to the server
	const created = args("frappe.flow.api.create_session");
	assert.deepEqual([created.agent, created.model], ["reviewer", null]);
	assert.deepEqual(args("frappe.flow.api.run"), { session: "S1", message: "hi", attachments: [] });
	await nextTick();
	plus().click();
	await nextTick();
	assert.deepEqual(
		menuRows().map((row) => row.textContent.trim()),
		["Attach files", "Skills"],
		"the agent is fixed once the conversation starts"
	);
	plus().click();
	await nextTick();
	assert.match(el.querySelector("header div[title]").title, /^Reviewer \/ /);
});

test("a setup form's record page creates a record at its new address, Cmd+S saving the form it is pressed over (in a frame, left to the page around it), asks before leaving unsaved edits, kept, the chat behind it as it was, and a deleted record leaves for the chat; one that never loads has nothing to lose", async (t) => {
	const { dialog } = await import("./helpers/components.js");
	await router.replace("/s/S1");
	const saved = { ...transport.answers };
	t.after(() => Object.assign(transport.answers, saved));
	const record = (name) => ({ doctype: "Flow Model", name, title: name, model_id: "m", enabled: 1 });
	const admin = { ...boot, permissions: { "Flow Model": ["read", "write", "create", "delete"] } };
	Object.assign(transport.answers, {
		"frappe.flow.api.boot": admin, // refetched once a model is saved
		"frappe.flow.api.list_sessions": [
			{ name: "S1", title: "Q3 plan" },
			{ name: "S2", title: "Hiring" },
		],
		"frappe.client.get": ({ name }) => {
			if (name === "Gone") throw new Error("Flow Model Gone not found");
			return record(name);
		},
		"frappe.client.insert": ({ doc }) => record(doc.title),
		"frappe.client.delete": {},
		"frappe.desk.search.search_link": [],
	});
	transport.calls.length = 0;
	const hosted = { ...hostMode({}) };
	const el = mountPage(t, { boot: admin }, hosted);
	// a file waits in the open chat's box, under the page that follows
	await until(() => called("frappe.flow.api.entries"));
	const chat = el.querySelector("textarea").closest("main");
	const filed = () => chat.querySelector("[title='notes.pdf']");
	const input = chat.querySelector("input[type=file]");
	Object.defineProperty(input, "files", {
		value: [new dom.window.File(["notes"], "notes.pdf", { type: "application/pdf" })],
	});
	input.dispatchEvent(new dom.window.Event("change", { bubbles: true }));
	await until(filed);
	const button = (label) =>
		[...el.querySelectorAll("main header button")].find((b) => b.textContent === label);
	const title = () => el.querySelector("main [data-control=Title] input");
	const type = (value) => {
		title().value = value;
		title().dispatchEvent(new Event("input"));
	};

	// a new record, then its own address in the new one's place
	await router.push("/models/new");
	await until(() => title());
	assert.equal(chat.style.display, "none");
	assert.ok(chat.hasAttribute("inert"));
	assert.equal(el.querySelector("main h1").textContent, "New model");
	type("Helper");
	await nextTick();
	assert.ok(button("Create"));
	// Cmd+S saves the form it is pressed over, not one under a dialog
	const pressSave = (target) =>
		target.dispatchEvent(
			new dom.window.KeyboardEvent("keydown", { key: "s", metaKey: true, bubbles: true })
		);
	// in the launcher's panel it is left to the page around it
	hosted.inPanel = true;
	pressSave(title());
	hosted.inPanel = false;
	await nextTick();
	assert.ok(!called("frappe.client.insert"));
	const over = document.body.appendChild(document.createElement("div"));
	over.setAttribute("role", "dialog");
	pressSave(over);
	over.remove();
	await nextTick();
	assert.ok(!called("frappe.client.insert"));
	pressSave(title());
	await until(() => router.currentRoute.value.path === "/models/Helper");
	assert.equal(args("frappe.client.insert").doc.title, "Helper");
	assert.equal(el.querySelector("main h1").textContent, "Helper");

	// an unsaved edit: leaving asks, Keep editing stays, Discard goes. Kept, the chat behind the
	// page is as it was, its file and all: a chat picked in the sidebar and the bar's New chat
	// each wait for the page to let go
	type("Helper 2");
	await nextTick();
	dialog.asked.length = 0;
	const keep = async (asked) => {
		await until(() => dialog.asked.length === asked);
		dialog.asked.at(-1).actions[0].onClick();
		await new Promise((resolve) => setTimeout(resolve));
		assert.equal(router.currentRoute.value.path, "/models/Helper");
		assert.ok(filed());
	};
	[...el.querySelectorAll("aside [data-stub=SidebarItem]")]
		.find((row) => row.textContent.includes("Hiring"))
		.click();
	await keep(1);
	el.querySelector("aside button[title='Hide sidebar']").click();
	await nextTick();
	el.querySelector("main header button[title='New chat']").click();
	await keep(2);
	el.querySelector("main header button[title='Show sidebar']").click();
	const go = router.push("/s/S1");
	await until(() => dialog.asked.length === 3);
	dialog.asked[2].actions[1].onClick();
	await go;
	assert.equal(router.currentRoute.value.path, "/s/S1");
	assert.ok(filed());

	// deleting from the bar's menu leaves for the chat, without asking about the edits
	await router.push("/models/Helper");
	await until(() => title());
	type("Helper 3");
	await nextTick();
	el.querySelector("main header button[title=More]").click();
	await nextTick();
	el.querySelector("main header [role=menuitem]").click();
	dialog.asked.at(-1).onConfirm({ close() {} });
	await until(() => router.currentRoute.value.path === "/s/S1");
	assert.deepEqual(args("frappe.client.delete"), { doctype: "Flow Model", name: "Helper" });
	assert.equal(dialog.asked.length, 4, "no discard question for a deleted record");

	// a record that never loads has no edits to lose: leaving it asks nothing
	await router.push("/models/Gone");
	await until(() => el.textContent.includes("Gone not found"));
	assert.doesNotMatch(el.querySelector("main header").textContent, /Unsaved changes/);
	router.push("/s/S1");
	await until(() => router.currentRoute.value.path === "/s/S1");
	assert.equal(dialog.asked.length, 4);
});

test("a new chat follows its agent's model over a reload, unless the user picked another", async (t) => {
	const user = { name: "follower@example.com" };
	const prefs = `flow.page.${user.name}.prefs`;
	const row = (name) => ({ name, title: name, model_id: `openai/${name}`, provider: "openai" });
	const on = (model) => ({
		...boot,
		user,
		models: ["First", "Second", "Third"].map(row),
		agents: [{ name: "flow", title: "Flow", model }],
	});
	const load = async (model) => {
		transport.answers["frappe.flow.api.boot"] = on(model);
		const el = document.createElement("div");
		const app = createApp(FlowPage, { boot: on(model) }).use(router);
		app.mount(el);
		await until(() => el.querySelector("fieldset button[title]"));
		const shown = el.querySelector("fieldset").innerHTML;
		app.unmount();
		return ["First", "Second", "Third"].filter((name) => shown.includes(`title="${name}`));
	};
	const pick = (model) =>
		localStorage.setItem(prefs, JSON.stringify({ ...JSON.parse(localStorage.getItem(prefs)), lastModel: model }));
	t.after(() => (transport.answers["frappe.flow.api.boot"] = boot));

	assert.deepEqual(await load("First"), ["First"]);
	assert.deepEqual(await load("Second"), ["Second"], "the admin changed the default");
	pick("Third");
	assert.deepEqual(await load("Second"), ["Third"]);
	assert.deepEqual(await load("First"), ["Third"], "a pick outlasts a new default");

	// a browser from before the page kept what it followed
	localStorage.removeItem(`flow.page.${user.name}.followed_model`);
	pick("First");
	assert.deepEqual(await load("First"), ["First"]);
	assert.deepEqual(await load("Second"), ["Second"]);
});

test("a new chat runs on the model its composer shows, and leaves one it can't name to the server", async (t) => {
	await router.replace("/");
	const row = (name) => ({ name, title: name, model_id: `openai/${name}`, provider: "openai" });
	// the page loads while its agent runs on `model`; by the time it sends, the default is Second
	const sent = async (name, model) => {
		const on = (now) => ({
			...boot,
			user: { name },
			models: ["First", "Second"].map(row),
			agents: [{ name: "flow", title: "Flow", model: now }],
		});
		transport.answers["frappe.flow.api.boot"] = on(model);
		const el = mountPage(t, { boot: on(model) });
		await until(() => el.querySelector("fieldset button[title]"));
		const shown = el.querySelector("fieldset button[title]").title;
		transport.answers["frappe.flow.api.boot"] = on("Second");
		transport.calls.length = 0;
		const textarea = el.querySelector("textarea");
		textarea.value = "hi";
		textarea.dispatchEvent(new Event("input"));
		await nextTick();
		el.querySelector("button[aria-label='Send']").click();
		await until(() => called("frappe.flow.api.run"));
		await router.replace("/");
		return [shown, args("frappe.flow.api.create_session").model];
	};
	t.after(() => (transport.answers["frappe.flow.api.boot"] = boot));

	assert.deepEqual(await sent("sends-shown@example.com", "First"), ["First", "First"]);
	assert.deepEqual(await sent("sends-none@example.com", null), ["Choose Model", null]);
	assert.deepEqual(await sent("sends-off@example.com", "Off"), ["Off", null]);
});

test("a new chat drops its agent's model when the default is cleared, and keeps the user's own pick", async (t) => {
	const user = { name: "cleared@example.com" };
	const prefs = `flow.page.${user.name}.prefs`;
	const row = (name) => ({ name, title: name, model_id: `openai/${name}`, provider: "openai" });
	const on = (model) => ({
		...boot,
		user,
		models: ["First", "Second"].map(row),
		agents: [{ name: "flow", title: "Flow", model }],
	});
	const last = () => JSON.parse(localStorage.getItem(prefs)).lastModel;
	const load = async (model) => {
		transport.answers["frappe.flow.api.boot"] = on(model);
		const el = document.createElement("div");
		const app = createApp(FlowPage, { boot: on(model) }).use(router);
		app.mount(el);
		await until(() => el.querySelector("fieldset button[title]"));
		app.unmount();
		return last();
	};
	t.after(() => (transport.answers["frappe.flow.api.boot"] = boot));

	assert.equal(await load("First"), "First");
	assert.equal(await load(null), undefined);
	for (const pick of ["First", "Second"]) {
		localStorage.setItem(prefs, JSON.stringify({ ...JSON.parse(localStorage.getItem(prefs)), lastModel: pick }));
		assert.equal(await load(null), pick);
	}
});

test("a chat waiting for the default model says why over its model picker, with a link for who may change it", async (t) => {
	await router.replace("/");
	// a new chat on its agent's `model`, in a browser that has picked none
	let users = 0;
	const show = async (model, fields) => {
		const user = { name: `waiting-${users++}@example.com` };
		const on = { ...boot, user, agents: [{ name: "flow", title: "Flow", model }], ...fields };
		transport.answers["frappe.flow.api.boot"] = on;
		const el = mountPage(t, { boot: on });
		await until(() => el.querySelector("textarea"));
		await nextTick();
		return el;
	};
	t.after(() => (transport.answers["frappe.flow.api.boot"] = boot));
	const off = { default_model: "Opus", default_model_needed: true };
	const line = (el) =>
		el.textContent.match(/(No default model|(Opus|Sonnet) (is off|can't answer|isn't available)).*?(default|different model)\./)?.[0];
	const link = (el) => [...el.querySelectorAll("button")].find((b) => / default$/.test(b.textContent.trim()));

	const admin = await show("Opus", off);
	assert.equal(line(admin), "Opus is off. Pick another model or change the default.");
	assert.ok(link(admin));

	assert.equal(
		line(await show("Sonnet", { ...off, default_model: "Sonnet" })),
		"Sonnet can't answer: its provider is off. Turn it on, pick another model or change the default."
	);
	const unset = await show(null, { ...off, default_model: null });
	assert.equal(line(unset), "No default model is set. Pick a model or choose a default.");
	assert.ok(link(unset));

	// boot asks nothing of who may not change the default: they keep the plain line
	const user = await show("Opus", { default_model: "Opus", default_model_needed: false });
	assert.equal(line(user), "Opus isn't available to you. Pick a different model.");
	assert.equal(link(user), undefined);
	// a chat on a model of its own has nothing to say of the default
	assert.equal(line(await show("Sonnet", off)), undefined);

	// a started chat keeps its model, which a new default can't change
	await router.replace("/s/S1");
	t.after(() => router.replace("/"));
	transport.answers["frappe.flow.api.session"] = { ...session, model: "Opus" };
	t.after(() => (transport.answers["frappe.flow.api.session"] = session));
	const started = await show("Opus", off);
	await until(() => line(started));
	assert.equal(line(started), "Opus isn't available to you. Pick a different model.");
});

test("boot is refetched only for the records it lists, skills when a skill or an agent changes, a renamed agent or model stays the one a new chat starts with, and settings open once on a blank record asked for", async (t) => {
	const { createPage } = await import("../src/page.js");
	let refreshes = 0;
	let skillReloads = 0;
	const models = [];
	const page = createPage(boot, {
		refresh: () => refreshes++,
		renamedModel: (...args) => models.push(args),
		reloadSkills: () => skillReloads++,
	});
	page.changed("Flow Skill");
	assert.equal(refreshes, 0);
	page.changed("Flow Model");
	page.changed("Flow Agent");
	page.changed("Flow Provider");
	assert.equal(refreshes, 3);
	assert.equal(skillReloads, 2);

	page.createRecord("models");
	assert.equal(page.state.settingsTab, "models");
	assert.equal(page.takeNewRecord("providers"), false);
	assert.equal(page.takeNewRecord("models"), true);
	assert.equal(page.takeNewRecord("models"), false);

	page.renamed("Flow Agent", "someone-else", "Other");
	page.renamed("Flow Skill", "flow", "Other");
	assert.equal(page.state.agent, "flow");
	page.renamed("Flow Agent", "flow", "Support");
	assert.equal(page.state.agent, "Support");
	assert.deepEqual(models, []);
	page.renamed("Flow Model", "GPT", "GPT Fast");
	assert.deepEqual(models, [["GPT", "GPT Fast"]]);

	// with a storage key, the agent outlasts a reload while boot still lists it
	const storageKey = "flow.page.saved";
	t.after(() => localStorage.removeItem(`${storageKey}.agent`));
	createPage(boot, { storageKey }).state.agent = "reviewer";
	await nextTick();
	assert.equal(createPage(boot, { storageKey }).state.agent, "reviewer");
	const onlyFlow = { ...boot, agents: boot.agents.slice(0, 1) };
	assert.equal(createPage(onlyFlow, { storageKey }).state.agent, "flow");
	// storage that refuses the write leaves the pick in place, unsaved
	const { setItem } = dom.window.Storage.prototype;
	dom.window.Storage.prototype.setItem = () => {
		throw new Error("QuotaExceededError");
	};
	t.after(() => (dom.window.Storage.prototype.setItem = setItem));
	const full = createPage(boot, { storageKey: "flow.page.full" });
	full.state.agent = "reviewer";
	await nextTick();
	assert.equal(full.state.agent, "reviewer");
	dom.window.Storage.prototype.setItem = setItem;
});

test("without a model the normal page shows the setup state and no composer, and keeps to the screen a phone's keyboard leaves; an admin connects there and picks a model, and anyone else is told an admin needs to", async (t) => {
	// the keyboard shrinks only the visible part of the page; a pinch zoom does too, by its scale
	const viewport = Object.assign(new dom.window.EventTarget(), { height: 844, scale: 1 });
	const { scrollTo } = dom.window;
	globalThis.visualViewport = viewport;
	dom.window.scrollTo = () => {};
	t.after(() => {
		delete globalThis.visualViewport;
		dom.window.scrollTo = scrollTo;
	});
	const el = mountPage(t, { boot: { ...boot, models: [] } });
	await until(() => called("frappe.flow.api.list_sessions"));
	await until(() => el.querySelector("[data-stub=SetupPanel]"));
	assert.ok(!el.textContent.includes("What can I help you with?"));
	assert.equal(el.querySelector("textarea"), null);
	assert.ok(
		!el.textContent.includes("can send messages"),
		"nor the read-only note in its place"
	);

	const resize = (height, scale = 1) => {
		Object.assign(viewport, { height, scale });
		viewport.dispatchEvent(new dom.window.Event("resize"));
		return document.documentElement.style.height;
	};
	assert.equal(resize(508), "508px");
	assert.equal(resize(422, 2), "844px");

	const { createPage } = await import("../src/page.js");
	const { toast } = await import("./helpers/components.js");
	const saved = { ...transport.answers };
	t.after(() => Object.assign(transport.answers, saved));
	let refreshes = 0;
	const mountSetup = (permissions, provider = null, siteKey = false) => {
		const page = createPage(
			{ ...boot, models: [], permissions, providers: provider ? [provider] : [], site_key: siteKey },
			{ refresh: () => refreshes++ }
		);
		const setup = document.createElement("div");
		const app = createApp(SetupPanel);
		app.provide("flowPage", page);
		app.mount(setup);
		t.after(() => app.unmount());
		return { page, setup };
	};

	// one who may add providers and models connects in place, their own server too
	const admin = mountSetup({ "Flow Provider": ["create"], "Flow Model": ["create"] });
	// the provider setup loads lazily, once; later mounts render it at once
	await until(() => admin.setup.querySelector("[data-stub=ConnectSetup]"));
	const connect = admin.setup.querySelector("[data-stub=ConnectSetup]");
	assert.ok(connect);
	// connected, boot is refetched for its models and everyone is told
	toast.shown.length = 0;
	connect.dispatchEvent(Object.assign(new Event("connected"), { service: { name: "Claude" } }));
	assert.equal(refreshes, 1);
	assert.deepEqual(toast.shown, ["Claude is connected for everyone"]);

	// connected, a model is picked from that provider; nothing is added on its own. Another
	// provider can be connected instead, and its models are picked from then
	const picking = mountSetup({ "Flow Provider": ["create"], "Flow Model": ["create"] }, "anthropic");
	const pick = () => picking.setup.querySelector("[data-stub=PickModel]");
	assert.equal(pick().getAttribute("provider"), "anthropic");
	refreshes = 0;
	pick().dispatchEvent(new Event("added"));
	assert.equal(refreshes, 1, "boot is refetched for the model");
	pick().dispatchEvent(new Event("switch"));
	await nextTick();
	const other = picking.setup.querySelector("[data-stub=ConnectSetup]");
	other.dispatchEvent(Object.assign(new Event("connected"), { service: { id: "openai", name: "ChatGPT" } }));
	await nextTick();
	assert.equal(pick().getAttribute("provider"), "openai");
	// switching again, both are ticked, and one picked again needs no key
	pick().dispatchEvent(new Event("switch"));
	await nextTick();
	const again = picking.setup.querySelector("[data-stub=ConnectSetup]");
	assert.equal(again.getAttribute("connected"), "anthropic,openai");
	again.dispatchEvent(Object.assign(new Event("use"), { id: "anthropic" }));
	await nextTick();
	assert.equal(pick().getAttribute("provider"), "anthropic");

	const keyed = mountSetup({ "Flow Provider": ["create"], "Flow Model": ["create"] }, null, true);
	const notice = () => keyed.setup.querySelector("[data-stub=SiteKeyNotice]");
	assert.ok(notice());
	assert.equal(keyed.setup.querySelector("[data-stub=ConnectSetup]"), null);
	refreshes = 0;
	notice().dispatchEvent(new Event("accepted"));
	assert.equal(refreshes, 1);
	notice().dispatchEvent(new Event("rejected"));
	await nextTick();
	assert.equal(notice(), null);
	assert.ok(keyed.setup.querySelector("[data-stub=ConnectSetup]"));

	// anyone else is told an admin needs to connect a provider
	const user = mountSetup({});
	assert.equal(user.setup.querySelector("[data-stub=ConnectSetup]"), null);
	assert.equal(user.setup.querySelector("button"), null);
	assert.ok(user.setup.textContent.includes("An admin needs to connect a provider first."));
});

test("the site key's notice links the processors, adds the key's provider once accepted and says why when it can't", async (t) => {
	const SiteKeyNotice = await loadComponent("@framework/ui/components/FlowSettings/SiteKeyNotice.vue");
	const saved = { ...transport.answers };
	t.after(() => Object.assign(transport.answers, saved));
	const events = [];
	const el = document.createElement("div");
	const app = createApp(SiteKeyNotice, {
		onAccepted: () => events.push("accepted"),
		onRejected: () => events.push("rejected"),
	});
	app.mount(el);
	t.after(() => app.unmount());
	const [accept, reject] = el.querySelectorAll("button");
	const settle = () => new Promise((resolve) => setTimeout(resolve));

	assert.ok(el.textContent.includes("third-party inference provider"));
	assert.equal(
		el.querySelector("a").href,
		"https://docs.frappe.io/legal/data-protection/data-processors#proposed-ai-processors"
	);
	reject.click();
	assert.deepEqual(events, ["rejected"]);

	transport.answers["frappe.flow.api.setup.use_site_key"] = { ok: false, message: "Couldn't reach Grove." };
	accept.click();
	await settle();
	assert.ok(el.textContent.includes("Couldn't reach Grove."));
	assert.equal(accept.disabled, false, "it can be tried again");

	transport.answers["frappe.flow.api.setup.use_site_key"] = { ok: true };
	accept.click();
	await settle();
	assert.deepEqual(events, ["rejected", "accepted"]);
	assert.equal(accept.disabled, false, "a failed boot refresh leaves it usable");
});

test("an explicit conversation URL opens even outside the recent session list, syncing a run that ended as it opened", async (t) => {
	await router.replace("/s/older");
	transport.calls.length = 0;
	const saved = { ...transport.answers };
	t.after(() => Object.assign(transport.answers, saved));
	const runs = (status) => ({ ...session, name: "older", runs: [{ name: "R1", status }] });
	Object.assign(transport.answers, {
		"frappe.flow.api.session": runs("Running"),
		"frappe.flow.api.entries": {
			entries: [
				{ type: "run_started", seq: 1, run_id: "a" },
				{ type: "run_ended", seq: 2, reason: "done" },
			],
			latest_seq: 2,
			preview: [],
		},
		"frappe.flow.api.sync_session": runs("Completed"),
	});
	mountPage(t);
	await until(
		() => called("frappe.flow.api.sync_session") || router.currentRoute.value.path !== "/s/older"
	);
	assert.equal(args("frappe.flow.api.session").session, "older");
	assert.equal(router.currentRoute.value.path, "/s/older");
	assert.deepEqual(args("frappe.flow.api.sync_session"), { session: "older" });
});

test("in the panel a chat that cannot open gives way to a new one without a word, unless an app asked for it", async (t) => {
	const { toast } = await import("./helpers/components.js");
	const saved = { ...transport.answers };
	const hosted = reactive({ panel: "desk", asked: null });
	t.after(() => Object.assign(transport.answers, saved));
	transport.answers["frappe.flow.api.session"] = ({ session }) => {
		throw new Error(`Flow Session ${session} not found`);
	};
	toast.errors.length = 0;

	// the chat the panel last showed, since deleted
	await router.replace("/s/gone");
	transport.calls.length = 0;
	mountPage(t, { boot }, hostMode(hosted));
	await until(() => called("frappe.flow.api.session") && router.currentRoute.value.path === "/");
	assert.deepEqual(toast.errors, []);

	// one an app asked for
	hosted.asked = "wrong";
	await router.replace("/s/wrong");
	await until(() => toast.errors.length);
	assert.deepEqual(toast.errors, ["Flow Session wrong not found"]);
	await until(() => router.currentRoute.value.path === "/");
});

test("the chat list offers the next page on demand and asks for it past the last row", async (t) => {
	const page = Array.from({ length: 100 }, (_, i) => ({
		name: `P${i}`,
		title: `Chat ${i}`,
		agent: "reviewer",
		model: "Sonnet",
		modified: `t${100 - i}`,
	}));
	transport.answers["frappe.flow.api.list_sessions"] = (args) =>
		args.before ? [{ ...page[0], name: "OLD", title: "Older chat", modified: "t0" }] : page;
	t.after(() => (transport.answers["frappe.flow.api.list_sessions"] = []));
	const el = mountPage(t);
	const loadMore = () =>
		[...el.querySelectorAll("button")].find((b) => b.textContent.trim() === "Load more");
	await until(() => loadMore());
	loadMore().click();
	await until(() => el.textContent.includes("Older chat"));
	const paged = transport.calls.filter(
		([name, a]) => name === "frappe.flow.api.list_sessions" && a.before
	);
	assert.deepEqual(
		paged.map(([, a]) => a.before),
		["t1"]
	);
	assert.equal(loadMore(), undefined, "a short page is the last");
});

test("a chat the user may only view shows no composer or menu, and only the owner's menu offers Share", async (t) => {
	transport.calls.length = 0;
	const chats = {
		theirs: { owner: "owner@example.com", owner_name: "Olive Owner", read_only: true },
		admins: { title: "Ann's chat", owner: "owner@example.com" },
		S1: { title: "Q3 plan" },
	};
	Object.assign(transport.answers, {
		"frappe.flow.api.session": ({ session: name }) => ({ ...session, name, ...chats[name] }),
		"frappe.flow.api.list_shares": [],
		"frappe.flow.api.find_users": [],
	});
	t.after(() => {
		transport.answers["frappe.flow.api.session"] = session;
		delete transport.answers["frappe.flow.api.list_shares"];
		delete transport.answers["frappe.flow.api.find_users"];
	});
	const header = (el) => el.querySelector("header")?.textContent ?? "";
	await router.replace("/s/theirs");
	const el = mountPage(t);
	// a viewer is told whose chat it is
	await until(() => el.textContent.includes("Only Olive Owner can send messages in this chat."));
	assert.equal(el.querySelector("textarea"), null);
	assert.equal(chatMenu(el), null, "nor a menu to share, rename or delete it");

	// someone else's chat offers no Share, even to a user who may write to it
	await router.replace("/s/admins");
	await until(() => header(el).includes("Ann's chat"));
	assert.ok(el.querySelector("textarea"));
	chatMenu(el).click();
	await nextTick();
	assert.deepEqual(menuItems(el), ["Rename", "Delete"]);
	chatMenu(el).click();

	// the owner's leads with Share, which opens the share dialog
	await router.replace("/s/S1");
	await until(() => header(el).includes("Q3 plan"));
	chatMenu(el).click();
	await nextTick();
	assert.deepEqual(menuItems(el), ["Share", "Rename", "Delete"]);
	[...el.querySelectorAll("header [role=menuitem]")][0].click();
	await until(() => el.querySelector("[role=dialog]"));
	assert.deepEqual(args("frappe.flow.api.list_shares"), { session: "S1" });
});

test("the share dialog opens with its members in, lists the owner and who may view, adds people found and removes them", async (t) => {
	const calls = [];
	let viewers = [ann];
	let listed;
	const { el, vm } = shareDialog(t, {
		shares(sid) {
			calls.push(["shares", sid]);
			return new Promise((resolve) => (listed = () => resolve(viewers)));
		},
		async findUsers(query) {
			calls.push(["find", query]);
			return [{ name: "tester@example.com", email: "tester@example.com", full_name: "Tester" }, ann, bob];
		},
		async share(sid, user) {
			calls.push(["share", sid, user]);
			return (viewers = [...viewers, bob]);
		},
		async unshare(sid, user) {
			calls.push(["unshare", sid, user]);
			return (viewers = viewers.filter((viewer) => viewer.name !== user));
		},
	});
	assert.equal(el.querySelector("[role=dialog]"), null);

	// it opens once its members are in, so it keeps its size
	vm.show();
	await nextTick();
	assert.equal(el.querySelector("[role=dialog]"), null, "not before its members are in");
	listed();
	await until(() => el.textContent.includes("ann@example.com"));
	assert.equal(
		el.querySelector("[role=dialog]").getAttribute("aria-label"),
		'Sharing "Q3 plan"'
	);
	// the owner leads the list and stays; each person added has a remove (×) button
	const row = (who) => [...el.querySelectorAll("li")].find((li) => li.textContent.includes(who));
	assert.equal(el.querySelectorAll("li").length, 2, "the owner and Ann, no loading row");
	assert.ok(row("tester@example.com").textContent.includes("Owner (you)"));
	assert.equal(row("tester@example.com").querySelector("button"), null);
	assert.equal(row("ann@example.com").querySelector("button").title, "Remove Ann's access");
	// the link is the chat's own page, which opens only for the people it is shared with
	const copy = el.querySelector("[data-stub=CopyButton]");
	assert.equal(copy.getAttribute("text"), "http://localhost/flow/s/S1");
	assert.equal(copy.textContent.trim(), "Copy link");
	const input = el.querySelector("[data-control=combobox] input");
	input.value = "o";
	input.dispatchEvent(new Event("input"));
	await until(() => calls.some(([kind, query]) => kind === "find" && query === "o"));
	// the people found leave out the owner and whoever may view already
	const options = () =>
		[...el.querySelectorAll("[data-control=combobox] button")].map((b) => b.textContent);
	await until(() => options().length);
	assert.deepEqual(options(), ["Bob"]);
	el.querySelector("[data-control=combobox] button").click();
	await until(() => el.textContent.includes("bob@example.com"));
	assert.deepEqual(options(), []);

	for (const who of ["ann@example.com", "bob@example.com"]) {
		row(who).querySelector("button").click();
		await until(() => !el.textContent.includes(who));
	}
	assert.equal(el.querySelectorAll("li").length, 1, "the owner stays");
	assert.deepEqual(
		calls.filter(([kind]) => kind !== "find"),
		[
			["shares", "S1"],
			["share", "S1", "u-bob"],
			["unshare", "S1", "u-ann"],
			["unshare", "S1", "u-bob"],
		]
	);

	// a list that doesn't come opens the dialog after a moment, saying it is loading
	const slow = shareDialog(t, {
		shares: () => new Promise(() => {}),
		findUsers: async () => [],
	});
	slow.vm.show();
	await until(() => slow.el.querySelector("[role=dialog]"));
	assert.ok(slow.el.textContent.includes("Loading…"));
});

test("the share dialog acts only on the chat it opened for, and a late list never undoes a newer one", async (t) => {
	const lists = [];
	const shared = [];
	const state = reactive({ sessionId: "S1", session: { title: "Q3 plan" } });
	const { el, vm } = shareDialog(
		t,
		{
			shares: () => new Promise((resolve) => lists.push(resolve)),
			findUsers: async () => [bob],
			share: async (sid, user) => {
				shared.push([sid, user]);
				return [ann, bob];
			},
		},
		{ state }
	);
	const dialog = () => el.querySelector("[role=dialog]");

	// another chat opening closes the dialog
	vm.show();
	await until(dialog);
	state.sessionId = "S2";
	await nextTick();
	assert.equal(dialog(), null, "it closes with its chat");

	// reopened there, the first chat's late list stays out, and adding asks for this chat
	vm.show();
	lists[0]([{ name: "u-carol", email: "carol@example.com", full_name: "Carol", user_image: null }]);
	await until(() => el.querySelector("[data-control=combobox] button"));
	assert.ok(!el.textContent.includes("carol@example.com"), "not the other chat's list");
	el.querySelector("[data-control=combobox] button").click();
	await until(() => el.textContent.includes("bob@example.com"));
	assert.deepEqual(shared, [["S2", "u-bob"]]);

	// this chat's own list, asked for before Bob was added, arrives last: Bob stays
	lists[1]([ann]);
	await new Promise((resolve) => setTimeout(resolve, 20));
	assert.ok(el.textContent.includes("bob@example.com"), "Bob stays");
});

test("the share dialog shows who else may view, and its owner opens the chat to every Flow user", async (t) => {
	const set = [];
	const state = reactive({ sessionId: "S1", session: { title: "Q3 plan" } });
	const pageState = reactive({ boot, generalAccess: { S1: "Restricted", S2: "Everyone" } });
	const { el, vm } = shareDialog(
		t,
		{
			shares: async () => [],
			findUsers: async () => [],
			// each reply waits for the test to send it
			setGeneralAccess: (sid, access) =>
				new Promise((resolve) => set.push([sid, access, () => resolve(access)])),
		},
		{ state, page: pageState }
	);
	vm.show();
	await until(() => el.querySelector("[role=dialog]"));
	const access = () => el.querySelector("[data-control=select]");
	const choices = () => [...access().querySelectorAll("button")];
	assert.equal(access().dataset.value, "Restricted");
	assert.deepEqual(
		choices().map((button) => button.textContent),
		["Only people you add", "Every Flow user"]
	);
	choices()[1].click();
	set[0][2]();
	await until(() => access().dataset.value === "Everyone");

	// a reply that comes back after another chat's dialog opened changes only its own chat
	choices()[0].click();
	state.sessionId = "S2";
	await nextTick();
	vm.show();
	await until(() => el.querySelector("[role=dialog]"));
	set[1][2]();
	await new Promise((resolve) => setTimeout(resolve, 20));
	assert.deepEqual(
		set.map(([sid, value]) => [sid, value]),
		[
			["S1", "Everyone"],
			["S1", "Restricted"],
		]
	);
	assert.deepEqual(pageState.generalAccess, { S1: "Restricted", S2: "Everyone" });
	assert.equal(access().dataset.value, "Everyone");
});

test("the thumbs show under a finished run, but not in a chat the user may only view", async (t) => {
	const FeedbackBar = await loadComponent("chat/FeedbackBar.vue");
	for (const [readOnly, buttons] of [
		[false, 2],
		[true, 0],
	]) {
		const el = document.createElement("div");
		document.body.append(el);
		const app = createApp(FeedbackBar, { turnKey: "turn:1" });
		app.provide("flow", { state: { sessionId: "S1" } });
		app.provide("flowPage", {
			state: { readOnly: { S1: readOnly } },
			runForTurn: () => ({ name: "R1", status: "Completed" }),
		});
		app.mount(el);
		t.after(() => {
			app.unmount();
			el.remove();
		});
		assert.equal(el.querySelectorAll("button").length, buttons);
	}
});

test("a loading chat shows the agent and model of its sidebar row, and names none opened from a link", async (t) => {
	await router.replace("/");
	const pending = [];
	transport.answers["frappe.flow.api.list_sessions"] = [
		{
			name: "listed",
			title: "Listed chat",
			agent: "reviewer",
			model: "Sonnet",
			modified: "2026-10-09",
		},
	];
	transport.answers["frappe.flow.api.session"] = ({ session: name }) =>
		new Promise((resolve) => pending.push(() => resolve({ ...session, name })));
	t.after(() => {
		transport.answers["frappe.flow.api.list_sessions"] = [];
		transport.answers["frappe.flow.api.session"] = session;
	});
	const el = mountPage(t);
	// the header names the agent before the chat's title
	const agent = () => el.querySelector("header div[title]")?.title.match(/^(.+?) \/ /)?.[1];
	await until(() => el.textContent.includes("Listed chat"));
	[...el.querySelectorAll("[data-stub=SidebarItem]")]
		.find((row) => row.textContent.includes("Listed chat"))
		.click();
	await until(() => pending.length === 1);
	await nextTick();
	assert.equal(agent(), "Reviewer");
	assert.ok(el.querySelector("button[title^='Sonnet']"));
	pending[0]();

	// opened from its link, a chat outside the list names neither until it loads
	await router.replace("/s/slow");
	await until(() => pending.length === 2);
	await nextTick();
	assert.equal(agent(), undefined);
	assert.ok(!el.textContent.includes("Choose Model"));
	pending[1]();
	await until(() => agent() === "Reviewer");
	assert.ok(el.textContent.includes("Sonnet"));
});

test("the page offers no thinking levels: the model button opens the models alone, and no command sets one", async (t) => {
	await router.replace("/");
	const el = mountPage(t);
	await until(() => el.querySelector("fieldset button[title='Sonnet']"));
	const model = el.querySelector("fieldset button[title='Sonnet']");
	model.click();
	await nextTick();
	assert.ok(model.parentElement.querySelector("[data-stub=ModelPalette]"));
	assert.equal(model.parentElement.querySelector("[data-palette-item]"), null);
	model.click();
	await nextTick();

	const textarea = el.querySelector("textarea");
	textarea.value = "/";
	textarea.dispatchEvent(new Event("input"));
	await nextTick();
	const commands = [...el.querySelectorAll("[data-palette-item]")].map((row) => row.textContent);
	assert.ok(commands.some((command) => command.includes("Choose the model")));
	assert.ok(!commands.some((command) => command.includes("Thinking")));
});

test("a first message sent while the chat list loads keeps the page on its new chat, as does an address with no chat", async (t) => {
	await router.replace("/");
	transport.calls.length = 0;
	const saved = { ...transport.answers };
	t.after(() => Object.assign(transport.answers, saved));
	const prefs = "flow.page.tester@example.com.prefs";
	localStorage.setItem(prefs, JSON.stringify({ lastSession: "OLD" }));
	t.after(() => localStorage.removeItem(prefs));
	// the page's own first list call is slow; the new chat's refresh is not
	let listed;
	let first = true;
	transport.answers["frappe.flow.api.list_sessions"] = () => {
		if (!first) return [{ name: "OLD", title: "Old chat" }];
		first = false;
		return new Promise((resolve) => (listed = resolve));
	};
	let created;
	transport.answers["frappe.flow.api.create_session"] = () =>
		new Promise((resolve) => (created = resolve));
	const el = mountPage(t);
	await until(() => called("frappe.flow.api.list_sessions"));

	const textarea = el.querySelector("textarea");
	textarea.value = "hi";
	textarea.dispatchEvent(new Event("input"));
	await nextTick();
	el.querySelector("button[aria-label='Send']").click();
	// the list lands while the new chat is still being made
	await until(() => called("frappe.flow.api.create_session"));
	listed([{ name: "OLD", title: "Old chat" }]);
	await new Promise((resolve) => setTimeout(resolve, 30));
	created(session);
	await until(() => called("frappe.flow.api.run"));
	assert.equal(router.currentRoute.value.path, "/s/S1");
	assert.ok(
		!transport.calls.some(([name, a]) => name === "frappe.flow.api.session" && a.session === "OLD")
	);

	// a reload at an address with no chat stays on a new one, though the last chat is listed
	await router.replace("/");
	await nextTick();
	localStorage.setItem(prefs, JSON.stringify({ lastSession: "OLD" }));
	transport.calls.length = 0;
	const reloaded = createApp(FlowPage, { boot }).use(router);
	reloaded.mount(document.createElement("div"));
	t.after(() => reloaded.unmount());
	await until(() => called("frappe.flow.api.list_sessions"));
	await new Promise((resolve) => setTimeout(resolve, 30));
	assert.equal(router.currentRoute.value.path, "/");
	assert.ok(!called("frappe.flow.api.session"));
});

test("on an app's page the chat is only the conversation, flat on its own surface; it reports its title to the app and leaves the window's keys, title and history to it", async (t) => {
	const { keyboardShortcuts } = await import("./helpers/components.js");
	const saved = { ...transport.answers };
	t.after(() => Object.assign(transport.answers, saved));
	transport.answers["frappe.flow.api.session"] = { ...session, name: "titled", title: "Q3 plan" };
	await router.replace("/");
	transport.calls.length = 0;
	keyboardShortcuts.length = 0;
	document.title = "Chat - CRM";
	const titles = [];
	const el = document.createElement("div");
	document.body.append(el);
	const admin = { ...boot, permissions: { "Flow Model": ["read", "write", "create", "delete"] } };
	const app = createApp(FlowPage, { boot: admin }).use(router);
	app.provide("flowMode", hostMode({ embedded: true }));
	app.provide("flowHost", { title: (title) => titles.push(title), actions() {} });
	app.mount(el);
	t.after(() => {
		app.unmount();
		el.remove();
	});
	await until(() => called("frappe.flow.api.list_sessions"));

	// the app's own sidebar lists the chats
	assert.equal(el.querySelector("aside"), null);
	assert.equal(el.querySelector("button[title='Show sidebar']"), null);
	assert.ok(!called("frappe.apps.get_apps"));
	assert.ok(!keyboardShortcuts.some((shortcut) => shortcut.combo === "Mod+K"));
	// one surface with the app's page: no raised card on the sidebar's colour
	const root = el.firstElementChild;
	assert.ok(!root.classList.contains("flow-sidebar-surface"));
	assert.ok(root.classList.contains("bg-surface-base"));
	const surface = el.querySelector("main").parentElement;
	assert.ok(!["md:m-1", "md:rounded-5", "md:shadow-sm"].some((name) => surface.classList.contains(name)));
	assert.ok(!el.querySelector("button[title='Close']"));
	assert.ok(!el.querySelector("button[title='Open in new tab']"));
	// Cmd/Ctrl+B and Cmd/Ctrl+, are the app's
	for (const key of ["b", ","]) {
		const press = new dom.window.KeyboardEvent("keydown", { key, metaKey: true, cancelable: true });
		window.dispatchEvent(press);
		assert.equal(press.defaultPrevented, false);
	}

	// told at mount too, so the app's header is right from the start
	assert.deepEqual(titles, [null]);
	await router.replace("/s/titled");
	await until(() => titles.length > 1);
	assert.deepEqual(titles, [null, "Q3 plan"]);
	await router.replace("/");
	await until(() => titles.length > 2);
	assert.deepEqual(titles, [null, "Q3 plan", null]);
	assert.equal(document.title, "Chat - CRM");

	// a record page leads back to the chat, with no list to float
	await router.replace("/models/new");
	await until(() => el.querySelector("button[title='Back to chat']"));
	assert.equal(el.querySelector("button[title='Show sidebar']"), null);
});

test("an app's page that cannot start the chat offers a reload and no close", async (t) => {
	const App = await loadComponent("App.vue");
	const saved = { ...transport.answers };
	transport.answers["frappe.flow.api.boot"] = () => {
		throw new Error("down");
	};
	t.after(() => Object.assign(transport.answers, saved));
	const labels = async (props) => {
		const el = document.createElement("div");
		const app = createApp(App, props);
		app.mount(el);
		t.after(() => app.unmount());
		await until(() => el.textContent.includes("down"));
		return [...el.querySelectorAll("button")].map((button) => button.textContent);
	};
	assert.deepEqual(await labels({ embedded: true }), ["Reload"]);
	assert.deepEqual(await labels({ panel: "app" }), ["Reload", "Close"]);
});

test("on an app's page the chat draws no header: the app's header gets its title and its actions from the island, at mount and as they change", async (t) => {
	const App = await loadComponent("App.vue");
	const saved = { ...transport.answers };
	const savedDialog = { ...coreDialog };
	t.after(() => {
		Object.assign(transport.answers, saved);
		Object.assign(coreDialog, savedDialog);
	});
	const chats = {
		mine: { title: "Q3 plan" },
		theirs: { title: "Their plan", owner: "owner@example.com", read_only: true },
		hiring: { title: "Hiring" },
	};
	transport.answers["frappe.flow.api.list_sessions"] = [
		{ name: "mine", title: "Q3 plan" },
		{ name: "hiring", title: "Hiring" },
	];
	transport.answers["frappe.flow.api.session"] = ({ session: name }) => ({ ...session, name, ...chats[name] });
	// a chat that has spent tokens
	const spent = { type: "usage", seq: 1, ts: 1, input_tokens: 1000, output_tokens: 200 };
	transport.answers["frappe.flow.api.entries"] = ({ session: name }) => ({
		entries: name === "mine" ? [spent] : [],
		latest_seq: name === "mine" ? 1 : 0,
		preview: [],
	});
	await router.replace("/s/mine");
	const titles = [];
	const reports = [];
	const el = document.createElement("div");
	document.body.append(el);
	const app = createApp(App, {
		boot,
		embedded: true,
		onTitle: (title) => titles.push(title),
		onActions: (actions) => reports.push(actions),
	}).use(router);
	app.mount(el);
	t.after(() => {
		app.unmount();
		el.remove();
	});
	const latest = () => reports.at(-1) ?? [];
	const labels = () => latest().map((action) => action.label);
	const action = (label) => latest().find((item) => item.label === label);
	const all = (actions) => ({
		label: "All chats",
		icon: "lucide-history",
		onClick: actions.find((item) => item.label === "All chats")?.onClick,
	});

	await until(() => labels().includes("Rename"));
	assert.equal(el.querySelector("header"), null);
	assert.equal(el.querySelector("aside"), null);
	assert.deepEqual(reports[0], [all(reports[0])], "at mount, before the chat loads, only the list applies");
	assert.deepEqual(titles, [null, "Q3 plan"]);
	// the header's chat menu, the chat list its clock opened in the panel, and the transcript its
	// token readout opened
	assert.deepEqual(latest(), [
		{ label: "Share", icon: "lucide-share-2", onClick: action("Share").onClick },
		{ label: "All chats", icon: "lucide-history", onClick: action("All chats").onClick },
		{ label: "Transcript", icon: "lucide-list", onClick: action("Transcript").onClick },
		{ label: "Rename", icon: "lucide-pen", onClick: action("Rename").onClick },
		{ label: "Delete", icon: "lucide-trash-2", onClick: action("Delete").onClick },
	]);
	const reported = reports.length;
	await new Promise((resolve) => setTimeout(resolve, 20));
	assert.equal(reports.length, reported, "nothing new to say, nothing reported");

	// Rename and Delete ask as the chat menu's do
	const asked = [];
	coreDialog.prompt = (options) => asked.push(options);
	coreDialog.confirm = (options) => asked.push(options);
	action("Rename").onClick();
	action("Delete").onClick();
	await until(() => asked.length === 2);
	assert.equal(asked[0].title, "Rename chat");
	assert.equal(asked[0].fields[0].defaultValue, "Q3 plan");
	assert.equal(asked[1].title, "Delete chat?");

	// All chats opens the panel's list of recent chats, where a row opens its chat
	const recent = () => el.querySelector("[data-stub=PalettePanel][title='Recent chats']");
	assert.equal(recent(), null);
	action("All chats").onClick();
	await until(recent);
	const rows = [...recent().querySelectorAll("[data-palette-item]")];
	assert.deepEqual(
		rows.map((row) => row.textContent),
		["Q3 plan", "Hiring"]
	);
	rows[1].click();
	await until(() => titles.at(-1) === "Hiring");
	assert.equal(router.currentRoute.value.path, "/s/hiring");
	assert.equal(recent(), null);

	// a chat the user may only view offers nothing to do to it, but the list
	await router.replace("/s/theirs");
	await until(() => titles.at(-1) === "Their plan" && labels().join() === "All chats");

	// nor does a new chat
	await router.replace("/s/mine");
	await until(() => labels().includes("Rename"));
	await router.replace("/");
	await until(() => titles.at(-1) === null && labels().join() === "All chats");
});

test("a panel and an app's page in one window each stay as they were mounted, whichever came last", async (t) => {
	const App = await loadComponent("App.vue");
	await router.replace("/s/S1");
	const mountApp = (props) => {
		const el = document.createElement("div");
		document.body.append(el);
		const app = createApp(App, { boot, ...props }).use(router);
		app.mount(el);
		t.after(() => {
			app.unmount();
			el.remove();
		});
		return el;
	};
	const page = mountApp({ embedded: true });
	const panel = mountApp({ panel: "desk" });
	const later = mountApp({ embedded: true });
	await until(() => panel.querySelector("header"));
	assert.equal(page.querySelector("header"), null);
	assert.equal(later.querySelector("header"), null);
});

test("a chat on an app's page marks its root and says so, and opens the chat window.flow.open() asks for", async (t) => {
	const App = await loadComponent("App.vue");
	await router.replace("/");
	let announced = 0;
	const announce = () => announced++;
	window.addEventListener("flow-embedded", announce);
	const el = document.createElement("div");
	document.body.append(el);
	const app = createApp(App, { boot, embedded: true }).use(router);
	app.mount(el);
	t.after(() => {
		window.removeEventListener("flow-embedded", announce);
		app.unmount();
		el.remove();
	});
	const root = el.querySelector("[data-flow-embedded]");
	assert.ok(root, "the launcher finds the chat by this mark");
	assert.equal(announced, 1);
	root.dispatchEvent(new CustomEvent("flow-open", { detail: { session: "S7" } }));
	await until(() => router.currentRoute.value.fullPath === "/s/S7");
});

test("a chat elsewhere is not marked as one on an app's page", async (t) => {
	const App = await loadComponent("App.vue");
	const el = document.createElement("div");
	document.body.append(el);
	const app = createApp(App, { boot, panel: "desk" }).use(router);
	app.mount(el);
	t.after(() => {
		app.unmount();
		el.remove();
	});
	assert.equal(el.querySelector("[data-flow-embedded]"), null);
});

test("FlowChat runs the chat on a router of its own, which the app drives by `path` and hears by `navigate`", async (t) => {
	const FlowChat = await loadComponent("FlowChat.vue");
	await router.replace("/s/S1");
	const routes = [];
	const el = document.createElement("div");
	document.body.append(el);
	const path = ref("/s/S4");
	const app = createApp({
		render: () => h(FlowChat, { path: path.value, onNavigate: (to) => routes.push(to) }),
	}).use(router);
	app.mount(el);
	t.after(() => {
		app.unmount();
		el.remove();
	});
	assert.ok(el.querySelector("[data-flow-embedded]"));
	await until(() => routes.at(-1) === "/s/S4");
	path.value = "/s/S5";
	await until(() => routes.at(-1) === "/s/S5");
	// the app's own router stays where it was
	assert.equal(router.currentRoute.value.fullPath, "/s/S1");
});
