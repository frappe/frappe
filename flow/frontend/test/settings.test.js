import assert from "node:assert/strict";
import test from "node:test";
import { JSDOM } from "jsdom";

const dom = new JSDOM("<body></body>", { url: "http://localhost/flow" });
for (const name of [
	"window",
	"document",
	"Document",
	"Element",
	"SVGElement",
	"HTMLElement",
	"Node",
	"Event",
])
	globalThis[name] = dom.window[name];
const { createApp, nextTick, reactive } = await import("vue");
const { dialog, loadComponent, loadModule, toast, transport } = await import(
	"./helpers/components.js"
);
const DocPanel = await loadComponent("@framework/ui/components/FlowSettings/DocPanel.vue");
const DocForm = await loadComponent("@framework/ui/components/FlowSettings/DocForm.vue");
const FieldControl = await loadComponent("@framework/ui/components/FlowSettings/FieldControl.vue");
const ConnectSetup = await loadComponent("@framework/ui/components/FlowSettings/ConnectSetup.vue");
const { getSpecs, newDoc } = await loadModule("@framework/ui/components/FlowSettings/specs.ts");

const changes = [];
const renames = [];
const newRecords = new Set(); // the tabs asked to open on a blank record, each taken once
// shadowDialog: mount in a dialog inside a shadow root, as in Flow's island
function mount(t, component, props, { can = () => true, boot = {}, shadowDialog = false } = {}) {
	const host = document.createElement("div");
	document.body.append(host);
	let el = host;
	if (shadowDialog) {
		el = host.attachShadow({ mode: "open" }).appendChild(document.createElement("div"));
		el.setAttribute("role", "dialog");
	}
	const app = createApp(component, props);
	app.provide("flowPage", {
		can,
		changed: (doctype) => changes.push(doctype),
		renamed: (...args) => renames.push(args),
		takeNewRecord: (key) => newRecords.delete(key),
		state: { boot },
	});
	app.mount(el);
	t.after(() => {
		app.unmount();
		host.remove();
	});
	return el;
}
async function until(check) {
	for (let i = 0; i < 100; i++) {
		if (check()) return;
		await new Promise((resolve) => setTimeout(resolve, 5));
	}
	assert.fail("timed out");
}
function type(el, value) {
	const input = el.querySelector("input");
	input.value = value;
	input.dispatchEvent(new Event("input", { bubbles: true }));
}
const spec = {
	doctype: "Flow Tool",
	label: "Tools",
	singular: "tool",
	titleField: "title",
	listFields: ["name", "title"],
	fields: [],
};

test("settings load and search beyond the first 200 records, keeping the rows shown until a search's arrive", async (t) => {
	const records = Array.from({ length: 401 }, (_, i) => ({
		name: `tool-${i}`,
		title: `Tool ${i}`,
	}));
	let finish;
	transport.answers["frappe.client.get_list"] = (args) => {
		const query = args.or_filters?.[0]?.[2]?.slice(1, -1);
		const rows = query ? records.filter((row) => row.title.includes(query)) : records;
		const page = rows.slice(args.limit_start, args.limit_start + args.limit_page_length);
		return query ? new Promise((resolve) => (finish = () => resolve(page))) : page;
	};
	const el = mount(t, DocPanel, { spec });
	await until(() => el.querySelectorAll("li").length === 200);
	[...el.querySelectorAll("button")]
		.find((button) => button.textContent === "Load more")
		.click();
	await until(() => el.querySelectorAll("li").length === 400);
	[...el.querySelectorAll("button")]
		.find((button) => button.textContent === "Load more")
		.click();
	await until(() => el.querySelectorAll("li").length === 401);
	assert.ok(
		![...el.querySelectorAll("button")].some((button) => button.textContent === "Load more")
	);
	type(el, "Tool 400");
	await until(() => finish);
	assert.equal(el.querySelectorAll("li").length, 401);
	finish();
	await until(() => el.querySelectorAll("li").length === 1);
	assert.ok(el.querySelector("li").textContent.includes("Tool 400"));
	assert.equal(transport.calls.at(-1)[1].limit_start, 0);
	el.querySelector("li button").click();
	await nextTick();
	assert.equal(el.querySelector("[data-stub=DocForm]").getAttribute("name"), "tool-400");
});

test("while server scripts are off, a tool that can't run says so in the list, and an agent names the ones it has", async (t) => {
	const boot = { unavailable_tools: ["frappe/execute", "weather"] };
	assert.match(getSpecs().tools.notice({ name: "weather" }, boot), /can't run/);
	assert.equal(getSpecs().tools.notice({ name: "frappe/create" }, boot), "");
	assert.equal(getSpecs().tools.notice({ name: "weather" }, {}), "");
	const tools = getSpecs().agents.fields.find((field) => field.name === "tools");
	const agent = { tools: ["frappe/create", "frappe/execute", "weather"] };
	assert.match(tools.note(agent, boot), /can't run: execute, weather\.$/);
	assert.equal(tools.note({ tools: ["frappe/create"] }, boot), "");

	transport.answers["frappe.client.get_list"] = () => [
		{ name: "frappe/create", title: "Create", type: "Imported", enabled: 1 },
		{ name: "frappe/execute", title: "Execute", type: "Imported", enabled: 1 },
	];
	const el = mount(t, DocPanel, { spec: getSpecs().tools }, { boot });
	await until(() => el.querySelectorAll("li").length === 2);
	assert.deepEqual(
		[...el.querySelectorAll("li")].map(
			(row) => row.querySelector("[data-stub=Badge]")?.getAttribute("label") ?? ""
		),
		["", "Unavailable"]
	);
});

test("an older settings search cannot overwrite a newer result", async (t) => {
	let finishOld;
	// 10 rows, so the list offers a search
	const tools = Array.from({ length: 10 }, (_, i) => ({ name: `tool-${i}`, title: `T ${i}` }));
	transport.answers["frappe.client.get_list"] = ({ or_filters }) => {
		if (!or_filters.length) return tools;
		if (or_filters[0][2] === "%Stale%") return new Promise((resolve) => (finishOld = resolve));
		return [{ name: "new", title: "Matching" }];
	};
	const el = mount(t, DocPanel, { spec });
	await until(() => el.querySelectorAll("li").length === 10);
	type(el, "Stale");
	await until(() => finishOld);
	type(el, "Matching");
	await until(() => el.querySelectorAll("li").length === 1);
	finishOld([{ name: "old", title: "Stale" }]);
	await new Promise((resolve) => setImmediate(resolve));
	assert.equal(el.querySelectorAll("li").length, 1);
	assert.ok(el.querySelector("li").textContent.includes("Matching"));
});

test("saving keeps the form open; deleting goes back to the list, without the record before it reloads; asked for from outside settings, the page opens on a blank record once", async (t) => {
	transport.answers["frappe.client.get_list"] = () => [
		{ name: "tool-1", title: "Tool 1" },
		{ name: "tool-2", title: "Tool 2" },
	];
	const el = mount(t, DocPanel, { spec });
	await until(() => el.querySelectorAll("li").length === 2);
	[...el.querySelectorAll("button")].find((b) => b.getAttribute("aria-label") === "New tool").click();
	await nextTick();
	// the form is a stub here, so emit its events for it
	const form = () => el.querySelector("[data-stub=DocForm]");
	form().__vueParentComponent.emit("saved", { name: "tool-2", title: "Tool 2" });
	await nextTick();
	assert.equal(form().getAttribute("name"), "tool-2");
	assert.equal(form().getAttribute("title"), "Edit tool");
	transport.answers["frappe.client.get_list"] = () => new Promise(() => {});
	form().__vueParentComponent.emit("deleted");
	await nextTick();
	assert.equal(form(), null);
	assert.deepEqual(
		[...el.querySelectorAll("li")].map((li) => li.textContent.trim()),
		["Tool 1"]
	);

	newRecords.add("tools");
	const asked = mount(t, DocPanel, { spec: { ...spec, key: "tools" } });
	assert.equal(asked.querySelector("[data-stub=DocForm]").getAttribute("title"), "New tool");
	const again = mount(t, DocPanel, { spec: { ...spec, key: "tools" } });
	assert.equal(again.querySelector("[data-stub=DocForm]"), null);
});

test("a record that comes with an app has no Delete; one made on the site has", async (t) => {
	const menu = async (record) => {
		transport.answers["frappe.client.get"] = () => ({ name: "source-1", title: "ToDo", ...record });
		const el = mount(t, DocForm, { spec: sourceSpec, name: "source-1" });
		await until(() => el.querySelector("input"));
		return el.querySelector("[aria-label='More actions']");
	};
	assert.equal(await menu({ is_system_generated: 1 }), null);
	assert.ok(await menu({ is_system_generated: 0 }));
});

test("a record page's menu holds the items its panel gives, before Delete", async (t) => {
	transport.answers["frappe.client.get"] = () => ({ name: "source-1", title: "ToDo" });
	const menuItems = [{ label: "Set as default", icon: "lucide-star", onClick() {} }];
	const el = mount(t, DocForm, { spec: sourceSpec, name: "source-1", menuItems });
	await until(() => el.querySelector("[aria-label='More actions']"));
	el.querySelector("[aria-label='More actions']").click();
	await nextTick();
	const items = [...el.querySelectorAll("[role=menuitem]")].map((b) => b.textContent);
	assert.deepEqual(items, ["Set as default", "Delete"]);
});

test("link and multilink search the server, keeping their options while it loads and the selection always", async (t) => {
	for (const typeName of ["link", "multilink"]) {
		transport.calls.length = 0;
		let finish;
		transport.answers["frappe.desk.search.search_link"] = ({ txt }) =>
			txt ? new Promise((resolve) => (finish = resolve)) : [{ value: "tool-1" }];
		const el = mount(t, FieldControl, {
			field: { name: "tools", type: typeName, label: "Tools", link: "Flow Tool" },
			doc: {
				doctype: "Flow Agent",
				tools: typeName === "multilink" ? ["selected"] : "selected",
			},
		});
		await until(() => el.textContent.includes("tool-1"));
		assert.ok(el.textContent.includes("selected"));
		type(el, "later");
		await until(() => finish);
		assert.ok(el.textContent.includes("tool-1"), typeName);
		finish([{ value: "tool-900", label: "A later tool" }]);
		await until(() => el.textContent.includes("A later tool"));
		assert.ok(!el.textContent.includes("tool-1"), typeName);
		assert.ok(el.textContent.includes("selected"), typeName);
		assert.equal(transport.calls.at(-1)[1].txt, "later");
		assert.equal(transport.calls.at(-1)[1].reference_doctype, "Flow Agent");
	}
	// with nothing picked, only the server's options show
	const empty = mount(t, FieldControl, {
		field: { name: "tools", type: "link", label: "Tools", link: "Flow Tool" },
		doc: { doctype: "Flow Agent", tools: "" },
	});
	await until(() => empty.querySelector("button"));
	assert.deepEqual(
		[...empty.querySelectorAll("button")].map((b) => b.textContent),
		["tool-1"]
	);
});

test("a link's untouched pick is not a search: every option shows, with the pick's label when it isn't among the first", async (t) => {
	const searched = [];
	transport.answers["frappe.desk.search.search_link"] = ({ txt }) => {
		searched.push(txt);
		const far = { value: "far", label: "Far Model" };
		return txt ? [far, { value: "far-2", label: "Far Model 2" }] : [{ value: "near", label: "Near Model" }];
	};
	const el = mount(t, FieldControl, {
		field: { name: "model", type: "link", label: "Model", link: "Flow Model" },
		doc: { doctype: "Flow Agent", model: "far" },
	});
	await until(() => el.textContent.includes("Near Model"));
	const options = () => [...el.querySelectorAll("button")].map((b) => b.textContent);
	// the combobox puts the pick's label in its input: first its name, then its title
	type(el, "far");
	await until(() => el.textContent.includes("Far Model"));
	type(el, "Far Model");
	await new Promise((resolve) => setTimeout(resolve, 700));
	assert.deepEqual(options(), ["Near Model", "Far Model"]);
	assert.deepEqual(searched, ["", "", "far", ""], "and it stops there");
});

test("an agent may leave its model empty and says what it then runs on; model pickers offer only models of their kind that are on", async (t) => {
	const saved = { ...transport.answers };
	t.after(() => Object.assign(transport.answers, saved));
	const searches = {};
	transport.answers["frappe.desk.search.search_link"] = ({ doctype, filters, reference_doctype }) => {
		if (doctype === "Flow Model") searches[reference_doctype] = filters;
		return [];
	};
	const specs = getSpecs();
	const field = (key, name) => specs[key].fields.find((item) => item.name === name);
	for (const [key, name] of [
		["agents", "model"],
		["flow_settings", "default_model"],
		["knowledge_settings", "embedding_model"],
	])
		mount(t, FieldControl, { field: field(key, name), doc: { doctype: specs[key].doctype } });
	await until(() => Object.keys(searches).length === 3);
	assert.deepEqual(searches, {
		"Flow Agent": { enabled: 1, embedding: 0 },
		"Flow Settings": { enabled: 1, embedding: 0 },
		"Flow Knowledge Settings": { enabled: 1, embedding: 1 },
	});

	const model = field("agents", "model");
	assert.ok(!model.required);
	assert.equal(model.note({ model: "" }, { default_model: "Sonnet" }), "Uses the default model, Sonnet.");
	assert.equal(model.note({ model: "" }, {}), "No default model is set. Pick a model here, or choose a default in General.");
	assert.equal(
		model.note({ model: "" }, { default_model: "Sonnet", default_model_needed: true }),
		"Uses the default model, Sonnet, which is off."
	);
	assert.equal(
		model.note({ model: "" }, { default_model: "Sonnet", default_model_needed: true, models: [{ name: "Sonnet" }] }),
		"Uses the default model, Sonnet, but its provider is off."
	);
	assert.equal(model.note({ model: "Opus" }, { default_model: "Sonnet" }), "");

	transport.answers["frappe.client.get_list"] = () => [
		{ name: "a1", title: "Follower", model: null, enabled: 1 },
		{ name: "a2", title: "Own", model: "Opus", enabled: 1 },
	];
	const el = mount(t, DocPanel, { spec: specs.agents }, { boot: { default_model: "Sonnet" } });
	await until(() => el.textContent.includes("Follower"));
	assert.match(el.textContent, /FollowerSonnet \(default\).*OwnOpus/);

	// General's row says what the default stops, until another one is picked
	const note = async (boot, doc = boot) => {
		transport.answers["frappe.client.get"] = () => ({ name: "Flow Settings", default_model: doc.default_model });
		const general = mount(t, DocForm, { spec: specs.flow_settings, rows: true }, { boot });
		await until(() => general.textContent.includes("Runs every agent"));
		return general.textContent.match(/without a model of its own\. ?(.*?)Helper model/)[1];
	};
	const needed = { default_model: "Sonnet", default_model_needed: true };
	assert.match(await note(needed), /^Off, so agents without their own model can't answer\./);
	assert.match(await note({ ...needed, models: [{ name: "Sonnet" }] }), /^Its provider is off, so agents/);
	assert.match(await note({ ...needed, default_model: null }), /^Not set, so agents/);
	assert.doesNotMatch(await note(needed, { default_model: "Opus" }), /can't answer/);
	assert.doesNotMatch(await note({ default_model: "Sonnet" }), /can't answer/);

	// turning the default off in its form asks first, as its switch in the list does
	const ask = (name) => specs.models.confirmSave({ name, enabled: 0 }, { enabled: 1 }, { default_model: "Sonnet" });
	assert.match(ask("Sonnet").message, /This is the default model/);
	assert.equal(ask("Opus"), null);
});

test("a read-only multilink still opens, showing only its picks and nothing to change, by name where its records can't be read", async (t) => {
	transport.answers["frappe.desk.search.search_link"] = () => [
		{ value: "tool-1", label: "Tool One" },
		{ value: "tool-2", label: "Tool Two" },
	];
	const props = {
		field: { name: "tools", type: "multilink", label: "Tools", link: "Flow Tool" },
		doc: { doctype: "Flow Agent", tools: ["selected", "tool-1"] },
		disabled: true,
	};
	const el = mount(t, FieldControl, props);
	await until(() => el.textContent.includes("Tool One"));
	const control = el.querySelector("[data-control=Tools]").__vueParentComponent;
	assert.equal(control.attrs.disabled, undefined);
	assert.deepEqual(control.props.options, [
		{ value: "selected", label: "selected", disabled: true },
		{ value: "tool-1", label: "Tool One", disabled: true },
	]);
	// an empty footer in place of Clear All / Select All
	assert.ok(control.slots.footer);

	// a Flow User may not search tools: the names show, with no search to refuse and no spinner
	transport.calls.length = 0;
	const names = mount(t, FieldControl, props, { can: () => false });
	await new Promise((resolve) => setTimeout(resolve, 350)); // past the search's debounce
	const shown = names.querySelector("[data-control=Tools]").__vueParentComponent;
	assert.deepEqual(transport.calls, []);
	assert.equal(shown.props.loading, false);
	assert.deepEqual(
		shown.props.options.map((option) => option.label),
		["selected", "tool-1"]
	);
});

test("a provider is picked from the list, and a saved one outside it still shows", (t) => {
	const field = getSpecs().providers.fields.find((f) => f.name === "provider");
	const labels = (el) => [...el.querySelectorAll("button")].map((b) => b.textContent);
	const doc = { doctype: "Flow Provider", provider: "" };
	const el = mount(t, FieldControl, { field, doc });
	assert.ok(labels(el).includes("Cerebras") && !labels(el).includes("LiteLLM proxy"));
	[...el.querySelectorAll("button")].find((b) => b.textContent === "Anthropic").click();
	assert.equal(doc.provider, "anthropic");

	const saved = mount(t, FieldControl, {
		field,
		doc: { doctype: "Flow Provider", provider: "bedrock" },
	});
	assert.equal(labels(saved).at(-1), "bedrock");
});

test("a server of one's own is connected under the name it is given, with its API", async (t) => {
	transport.answers["frappe.flow.api.setup.setup_options"] = { ollama: [] };
	transport.answers["frappe.flow.api.setup.connect"] = { ok: true };
	const connected = [];
	const el = mount(t, ConnectSetup, { list: true, onConnected: (event) => connected.push(event) });
	const tile = () => [...el.querySelectorAll("button")].find((b) => b.textContent.includes("Custom provider"));
	await until(tile);
	tile().click();
	await nextTick();
	const control = (label) => el.querySelector(`[data-control="${label}"]`);
	type(control("Name"), "My-Server ");
	[...control("API").querySelectorAll("button")].find((b) => b.textContent === "Anthropic messages").click();
	type(control("Server URL"), "https://ai.example.com/v1");
	await nextTick();
	el.querySelector("form").dispatchEvent(new Event("submit"));
	await until(() => connected.length);

	const [, args] = transport.calls.findLast(([method]) => method === "frappe.flow.api.setup.connect");
	assert.deepEqual(args, {
		provider: "my-server",
		api_key: "",
		base_url: "https://ai.example.com/v1",
		api: "anthropic_messages",
	});
	assert.deepEqual(connected[0].service, { id: "my-server", name: "my-server", server: true });
});

test("Azure is connected with its key and its resource's endpoint", async (t) => {
	transport.answers["frappe.flow.api.setup.setup_options"] = { ollama: [] };
	transport.answers["frappe.flow.api.setup.connect"] = { ok: true };
	const connected = [];
	const el = mount(t, ConnectSetup, { list: true, onConnected: (event) => connected.push(event) });
	const tile = () => [...el.querySelectorAll("button")].find((b) => b.textContent.includes("Azure"));
	await until(tile);
	tile().click();
	await nextTick();
	const control = (label) => el.querySelector(`[data-control="${label}"]`);
	const asked = () => transport.calls.filter(([method]) => method === "frappe.flow.api.setup.connect").length;
	const before = asked();
	// the key alone connects nothing: the resource has an address of its own
	type(control("API key"), "azure-key");
	await nextTick();
	el.querySelector("form").dispatchEvent(new Event("submit"));
	await nextTick();
	assert.equal(asked(), before);
	type(control("Endpoint"), "https://acme.openai.azure.com ");
	await nextTick();
	el.querySelector("form").dispatchEvent(new Event("submit"));
	await until(() => connected.length);

	const [, args] = transport.calls.findLast(([method]) => method === "frappe.flow.api.setup.connect");
	assert.deepEqual(
		[args.provider, args.api_key, args.base_url, args.api],
		["azure", "azure-key", "https://acme.openai.azure.com", undefined]
	);
	assert.equal(connected[0].service.id, "azure");
});

test("a provider's models show without its prefix, a late answer for another is dropped, and a typed id stays when none come", async (t) => {
	const field = getSpecs().models.fields.find((f) => f.name === "model_id");
	const pending = {};
	transport.answers["frappe.flow.doctype.flow_model.flow_model.get_provider_models"] = ({
		provider,
	}) => new Promise((resolve) => (pending[provider] = resolve));
	const doc = reactive({ doctype: "Flow Model", provider: "openrouter", model_id: "" });
	const el = mount(t, FieldControl, { field, doc });
	await until(() => pending.openrouter);
	doc.provider = "custom";
	await until(() => pending.custom);
	pending.custom(["custom/openai/gpt-6-sol"]);
	await until(() => el.textContent.includes("gpt-6-sol"));
	pending.openrouter(["openrouter/anthropic/claude-sonnet-4.6"]);
	await new Promise((resolve) => setImmediate(resolve));

	const options = [...el.querySelectorAll("button")];
	assert.deepEqual(
		options.map((b) => b.textContent),
		["openai/gpt-6-sol", "Use the typed id"]
	);
	options[0].click();
	assert.equal(doc.model_id, "custom/openai/gpt-6-sol");

	// an id typed while the list loads stays when no list comes back
	doc.provider = "my-server";
	await until(() => pending["my-server"]);
	type(el, "acme/model-x");
	pending["my-server"]([]);
	await until(() => doc.model_id === "acme/model-x");
	await nextTick();
	assert.equal(el.querySelector("input").value, "acme/model-x");
});

// a Frappe JSON column carries a json_valid check, which an empty string fails
const sourceSpec = {
	doctype: "Flow Knowledge Source",
	label: "Knowledge",
	singular: "source",
	titleField: "title",
	listFields: ["name", "title"],
	fields: [
		{ name: "title", label: "Title", type: "text" },
		{ name: "filters", label: "Filters", type: "code", language: "json" },
	],
};

async function saveSource(t, name, answers) {
	transport.calls.length = 0;
	Object.assign(transport.answers, answers);
	const el = mount(t, DocForm, { spec: sourceSpec, name });
	await until(() => el.querySelector("input"));
	type(el, "ToDo");
	await nextTick();
	[...el.querySelectorAll("button")]
		.find((b) => b.textContent.trim() === (name ? "Save" : "Create"))
		.click();
	await until(() =>
		transport.calls.some(
			([method]) => method.startsWith("frappe.client.") && method !== "frappe.client.get"
		)
	);
	return transport.calls.find(([method]) =>
		["frappe.client.insert", "frappe.client.save"].includes(method)
	)[1].doc;
}

test("Cmd+S saves a form in a dialog inside Flow's shadow root, where a window listener sees only the root's host", async (t) => {
	transport.calls.length = 0;
	Object.assign(transport.answers, {
		"frappe.client.insert": ({ doc }) => ({ ...doc, name: "source-2" }),
	});
	const el = mount(t, DocForm, { spec: sourceSpec, name: null }, { shadowDialog: true });
	await until(() => el.querySelector("input"));
	type(el, "ToDo");
	await nextTick();
	el.querySelector("input").dispatchEvent(
		new dom.window.KeyboardEvent("keydown", {
			key: "s",
			metaKey: true,
			bubbles: true,
			composed: true,
		})
	);
	await until(() => transport.calls.some(([method]) => method === "frappe.client.insert"));
});

test("an untouched JSON field is saved as no value and a filled one as written; the toast says Created or Saved", async (t) => {
	toast.shown.length = 0;
	const created = await saveSource(t, null, {
		"frappe.client.insert": ({ doc }) => ({ ...doc, name: "source-1" }),
	});
	assert.equal(created.filters, null);
	assert.equal(created.title, "ToDo");
	await until(() => toast.shown.length === 1);
	const saved = await saveSource(t, "source-1", {
		"frappe.client.get": () => ({
			name: "source-1",
			title: "Old",
			filters: '{"status": "Open"}',
		}),
		"frappe.client.save": ({ doc }) => doc,
	});
	assert.equal(saved.filters, '{"status": "Open"}');
	await until(() => toast.shown.length === 2);
	assert.deepEqual(toast.shown, ["Created", "Saved"]);
});

test("a new record leaves read-only fields out, so the server fills their defaults", () => {
	assert.equal("source" in newDoc(getSpecs().memories), false);
	assert.equal("status" in newDoc(getSpecs().knowledge_sources), false);
});

const agentSpec = {
	doctype: "Flow Agent",
	label: "Agents",
	singular: "agent",
	titleField: "title",
	listFields: ["name", "title"],
	fields: [
		{ name: "title", label: "Title", type: "text", rename: true },
		{ name: "description", label: "Description", type: "text" },
	],
};

// opens the agent "Helper" (or a new one), types the edits and presses the button
const saves = [];
async function editAgent(t, name, edits, answers = {}) {
	transport.calls.length = 0;
	changes.length = 0;
	renames.length = 0;
	saves.length = 0;
	toast.shown.length = 0;
	Object.assign(transport.answers, {
		"frappe.client.get": (args) => ({ name: args.name, title: args.name, description: "Old" }),
		"frappe.client.insert": ({ doc }) => ({ ...doc, name: doc.title }),
		"frappe.client.save": ({ doc }) => doc,
		"frappe.client.rename_doc": ({ new_name }) => new_name,
		...answers,
	});
	const el = mount(t, DocForm, { spec: agentSpec, name, onSaved: (doc) => saves.push(doc) });
	await until(() => el.querySelector("input"));
	for (const [label, value] of Object.entries(edits))
		type(el.querySelector(`[data-control="${label}"]`), value);
	await nextTick();
	[...el.querySelectorAll("button")]
		.find((b) => b.textContent.trim() === (name ? "Save" : "Create"))
		.click();
	return el;
}
const methods = () => transport.calls.map(([method]) => method);

test("a saved record's changed title renames it, after saving its other edits; a new record's is only inserted", async (t) => {
	await editAgent(t, null, { Title: "Helper" });
	await until(() => toast.shown.length);
	assert.deepEqual(methods(), ["frappe.client.insert"]);
	assert.deepEqual(toast.shown, ["Created"]);

	const calls = (method) => transport.calls.filter(([name]) => name === method);
	for (const [edits, first] of [
		[{ Title: " Support Helper " }, []],
		[{ Title: "Support Helper", Description: "New" }, ["frappe.client.save"]],
	]) {
		const el = await editAgent(t, "Helper", edits);
		await until(() => toast.shown.length);
		assert.deepEqual(methods(), [
			"frappe.client.get",
			...first,
			"frappe.client.rename_doc",
			"frappe.client.get",
		]);
		// the other edits save under the current name
		for (const [, { doc }] of calls("frappe.client.save"))
			assert.deepEqual([doc.title, doc.description], ["Helper", "New"]);
		assert.deepEqual(calls("frappe.client.rename_doc")[0][1], {
			doctype: "Flow Agent",
			old_name: "Helper",
			new_name: "Support Helper",
		});
		assert.equal(transport.calls.at(-1)[1].name, "Support Helper");
		assert.deepEqual(renames, [["Flow Agent", "Helper", "Support Helper"]]);
		assert.deepEqual(toast.shown, ["Renamed"]);
		assert.equal(el.querySelector('[data-control="Title"] input').value, "Support Helper");
	}
});

test("a refused rename keeps the typed title and says why; edits saved before it still reach the list and the page", async (t) => {
	const el = await editAgent(
		t,
		"Helper",
		{ Title: "Support", Description: "New" },
		{
			"frappe.client.rename_doc": () => {
				throw new Error("Another Flow Agent with name Support exists");
			},
		}
	);
	await until(() => el.textContent.includes("Another Flow Agent with name Support exists"));
	assert.equal(el.querySelector('[data-control="Title"] input').value, "Support");
	assert.deepEqual(renames, []);
	assert.deepEqual(toast.shown, []);
	assert.deepEqual(changes, ["Flow Agent"]);
	assert.deepEqual(
		saves.map((doc) => [doc.name, doc.description]),
		[["Helper", "New"]]
	);
});

test("a warning sent with a save that worked shows, its other messages don't", async () => {
	const { call } = await loadModule("@framework/ui/components/FlowSettings/host.ts");
	transport.answers["frappe.client.save"] = { name: "Embed" };
	transport.messages["frappe.client.save"] = [
		{ message: "Saved, but <b>Knowledge</b> can't use it yet", indicator: "orange" },
		{ message: "Renamed", indicator: "green", alert: 1 },
	].map((message) => JSON.stringify(message));
	toast.warnings.length = 0;
	assert.deepEqual(await call("frappe.client.save"), { name: "Embed" });
	delete transport.messages["frappe.client.save"];
	assert.deepEqual(toast.warnings, ["Saved, but Knowledge can't use it yet"]);
});

test("a settings list and an opened record show the spinner until they load", async (t) => {
	const saved = { ...transport.answers };
	t.after(() => Object.assign(transport.answers, saved));
	let list, record;
	transport.answers["frappe.client.get_list"] = () => new Promise((resolve) => (list = resolve));
	transport.answers["frappe.client.get"] = () => new Promise((resolve) => (record = resolve));

	const panel = mount(t, DocPanel, { spec });
	await until(() => list);
	assert.ok(panel.querySelector("[data-stub=LoadingText]"));
	list([]);
	await until(() => !panel.querySelector("[data-stub=LoadingText]"));

	const form = mount(t, DocForm, { spec: sourceSpec, name: "source-1" });
	await until(() => record);
	assert.ok(form.querySelector("[data-stub=LoadingText]"));
	record({ name: "source-1", title: "Old" });
	await until(() => form.querySelector("input"));
	assert.equal(form.querySelector("[data-stub=LoadingText]"), null);
});

test("the Models tab lists each provider's models, switches one on without asking it, adds one more from the provider's list once it answers, and turns a provider off", async (t) => {
	const ModelsPanel = await loadComponent("@framework/ui/components/FlowSettings/ModelsPanel.vue");
	const saved = { ...transport.answers };
	t.after(() => Object.assign(transport.answers, saved));
	const sonnet = { name: "Claude Sonnet 5.5", title: "Claude Sonnet 5.5", model_id: "anthropic/claude-sonnet-5-5", enabled: 1 };
	const opus = {
		name: "Claude Opus 5.5",
		title: "Claude Opus 5.5",
		model_id: "anthropic/claude-opus-5-5",
		enabled: 0,
	};
	let enabled = 1;
	transport.answers["frappe.flow.api.setup.services"] = () => ({
		services: [{ name: "anthropic", label: "Anthropic", enabled, models: [{ ...sonnet }, { ...opus }] }],
		other: [],
	});
	const el = mount(t, ModelsPanel);
	await until(() => el.textContent.includes("Claude Opus 5.5"));
	assert.ok(el.textContent.includes("Anthropic2 models"));
	const button = (label) => [...el.querySelectorAll("button")].find((b) => b.textContent.trim() === label);

	// switched on, it's saved on and nothing else is asked; what the server warns of stays under its
	// provider, where a toast would pass behind the settings
	let switched = null;
	const refused = "Saved, but Knowledge can't use this model yet: Invalid API key";
	transport.messages["frappe.client.set_value"] = [JSON.stringify({ message: refused, indicator: "orange" })];
	transport.answers["frappe.client.set_value"] = (args) => void (switched = args);
	el.querySelector("[aria-label='Claude Opus 5.5 on']").click();
	await until(() => switched);
	assert.deepEqual(switched, { doctype: "Flow Model", name: "Claude Opus 5.5", fieldname: "enabled", value: 1 });
	await until(() => el.textContent.includes(refused));
	delete transport.messages["frappe.client.set_value"];

	// the provider's own list, without the models it has; the picked one is added and checked
	transport.answers["frappe.flow.doctype.flow_model.flow_model.get_provider_models"] = [
		"anthropic/claude-sonnet-5-5",
		"anthropic/claude-haiku-5-5",
	];
	const added = [];
	transport.answers["frappe.flow.api.setup.add_model"] = ({ model_id }) => {
		if (model_id === "anthropic/claude-nope")
			return { check: { ok: false, reason: "not_offered", message: "Anthropic has no model called claude-nope." } };
		added.push(model_id);
		const title = model_id === "anthropic/claude-haiku-5-5" ? "Claude Haiku 5.5" : "Claude Next";
		return { name: title, title, model_id, enabled: 1, check: { ok: true } };
	};
	button("Add model").click();
	await until(() => el.querySelectorAll("[role=option]").length);
	const options = () => [...el.querySelectorAll("[role=option]")].map((o) => o.textContent);
	assert.deepEqual(options(), ["claude-haiku-5-5"]);
	// one the list leaves out is taken as typed, with or without its provider's prefix
	const search = el.querySelector("[data-stub=Combobox] input");
	for (const typed of ["claude-next", "anthropic/claude-next"]) {
		search.value = typed;
		search.dispatchEvent(new Event("input"));
		await nextTick();
		assert.deepEqual(options(), [`Use “${typed}”`]);
	}
	// picked, the typed one is added as the provider's
	[...el.querySelectorAll("[role=option]")].find((o) => o.textContent.startsWith("Use")).click();
	await until(() => el.textContent.includes("Claude Next"));
	assert.deepEqual(added, ["anthropic/claude-next"]);
	// one that doesn't answer isn't added: why shows under the provider until Add model opens again
	search.value = "claude-nope";
	search.dispatchEvent(new Event("input"));
	await nextTick();
	[...el.querySelectorAll("[role=option]")].find((o) => o.textContent.startsWith("Use")).click();
	await until(() => el.textContent.includes("Anthropic has no model called claude-nope."));
	assert.ok(!el.textContent.includes("claude-nope details"), "no row for it");
	button("Add model").click();
	await nextTick();
	button("Add model").click();
	await until(() => el.querySelector("[data-stub=Combobox] input"));
	assert.ok(!el.textContent.includes("no model called"));
	const search2 = el.querySelector("[data-stub=Combobox] input");
	// a part of a listed one is searched, and still offered last as typed; a whole one only once
	search2.value = "haiku";
	search2.dispatchEvent(new Event("input"));
	await nextTick();
	assert.deepEqual(options(), ["claude-haiku-5-5", "Use “haiku”"]);
	search2.value = "claude-haiku-5-5";
	search2.dispatchEvent(new Event("input"));
	await nextTick();
	assert.deepEqual(options(), ["claude-haiku-5-5"]);
	changes.length = 0;
	el.querySelector("[role=option]").click();
	await until(() => el.textContent.includes("Claude Haiku 5.5"));
	assert.ok(changes.includes("Flow Model"));

	// turned off from its menu, the provider reloads as off
	let turnedOff = null;
	transport.answers["frappe.client.set_value"] = (args) => {
		turnedOff = args;
		enabled = 0;
	};
	el.querySelector("[aria-label='Anthropic settings']").click();
	await nextTick();
	[...el.querySelectorAll("[role=menuitem]")].find((b) => b.textContent === "Turn off").click();
	await until(() => dialog.asked.at(-1)?.confirmLabel === "Turn off");
	assert.equal(turnedOff, null, "nothing saves before the confirm");
	dialog.asked.at(-1).onConfirm({ close() {} });
	await until(() => turnedOff);
	assert.deepEqual(turnedOff, { doctype: "Flow Provider", name: "anthropic", fieldname: "enabled", value: 0 });
	await until(() => !button("Add model"));
});

test("an Azure model deployed under another name is added once that name is given", async (t) => {
	const ModelsPanel = await loadComponent("@framework/ui/components/FlowSettings/ModelsPanel.vue");
	const saved = { ...transport.answers };
	t.after(() => Object.assign(transport.answers, saved));
	transport.answers["frappe.flow.api.setup.services"] = () => ({
		services: [
			{ name: "azure", label: "Azure", enabled: 1, base_url: "https://acme.openai.azure.com", models: [] },
		],
		other: [],
	});
	transport.answers["frappe.flow.doctype.flow_model.flow_model.get_provider_models"] = ["azure/gpt-x"];
	const asked = [];
	transport.answers["frappe.flow.api.setup.add_model"] = (args) => {
		asked.push(args);
		if (args.deployment === "slow")
			return { check: { ok: false, reason: "unreachable", message: "Couldn't reach Azure from this server." } };
		const message = args.deployment
			? `Azure has no deployment called ${args.deployment}.`
			: "Azure doesn't offer this model to your key.";
		if (args.deployment !== "prod") return { check: { ok: false, reason: "not_offered", message } };
		return { name: "GPT-x", title: "GPT-x", model_id: "azure/gpt-x", enabled: 1, check: { ok: true } };
	};
	const el = mount(t, ModelsPanel);
	await until(() => el.textContent.includes("No models yet."));
	const deployment = () => el.querySelector("form [data-control=text]");
	assert.equal(deployment(), null);
	[...el.querySelectorAll("button")].find((b) => b.textContent.trim() === "Add model").click();
	await until(() => el.querySelectorAll("[role=option]").length);
	el.querySelector("[role=option]").click();
	await until(deployment);
	assert.ok(el.textContent.includes("If your deployment of gpt-x has another name, enter it."));
	assert.deepEqual(asked, [{ provider: "azure", model_id: "azure/gpt-x" }]);

	// a name Azure doesn't have stays in the box, to be corrected
	type(deployment(), "typo");
	await nextTick();
	el.querySelector("form").dispatchEvent(new Event("submit"));
	await until(() => el.textContent.includes("Azure has no deployment called typo."));
	assert.equal(deployment().querySelector("input").value, "typo");
	// as does one that got no answer
	type(deployment(), "slow");
	await nextTick();
	el.querySelector("form").dispatchEvent(new Event("submit"));
	await until(() => el.textContent.includes("Couldn't reach Azure from this server."));
	assert.equal(deployment().querySelector("input").value, "slow");

	type(deployment(), " prod ");
	await nextTick();
	el.querySelector("form").dispatchEvent(new Event("submit"));
	await until(() => el.textContent.includes("GPT-x"));
	assert.deepEqual(asked[3], { provider: "azure", model_id: "azure/gpt-x", deployment: "prod" });
	assert.equal(deployment(), null);
});

test("a provider is deleted from its menu with its models", async (t) => {
	const ModelsPanel = await loadComponent("@framework/ui/components/FlowSettings/ModelsPanel.vue");
	const saved = { ...transport.answers };
	t.after(() => Object.assign(transport.answers, saved));
	let gone = false;
	transport.answers["frappe.flow.api.setup.services"] = () => ({
		services: [
			{ name: "anthropic", label: "Anthropic", enabled: 1, models: [] },
			...(gone
				? []
				: [{ name: "gateway", label: "gateway.example.com", enabled: 0, models: [{ name: "Mine", title: "Mine", model_id: "gateway/mine", enabled: 1 }] }]),
		],
		other: [],
	});
	const removed = [];
	transport.answers["frappe.flow.api.setup.remove_provider"] = ({ provider }) => void removed.push(provider);
	const el = mount(t, ModelsPanel);
	await until(() => el.textContent.includes("gateway.example.com"));
	const items = async (label) => {
		el.querySelector(`[aria-label='${label} settings']`).click();
		await nextTick();
		return [...el.querySelectorAll("[role=menuitem]")];
	};
	assert.ok((await items("Anthropic")).some((b) => b.textContent === "Delete"));
	(await items("gateway.example.com")).findLast((b) => b.textContent === "Delete").click();
	const asked = dialog.asked.at(-1);
	assert.equal(asked.message, "“gateway.example.com” and its 1 model will be permanently removed.");
	gone = true;
	await asked.onConfirm({ close() {} });
	assert.deepEqual(removed, ["gateway"]);
	await until(() => !el.textContent.includes("gateway.example.com"));
});

test("every model row has a menu; a chat model that is on is made the default from it", async (t) => {
	const ModelsPanel = await loadComponent("@framework/ui/components/FlowSettings/ModelsPanel.vue");
	const saved = { ...transport.answers };
	t.after(() => Object.assign(transport.answers, saved));
	transport.answers["frappe.flow.api.setup.services"] = () => ({
		services: [
			{
				name: "openai",
				label: "OpenAI",
				enabled: 1,
				models: [
					{ name: "Big", title: "Big", model_id: "openai/big", enabled: 1 },
					{ name: "Small", title: "Small", model_id: "openai/small", enabled: 1 },
					{ name: "Old", title: "Old", model_id: "openai/old", enabled: 0 },
					{ name: "Embed", title: "Embed", model_id: "openai/embed", enabled: 1, embedding: 1 },
				],
			},
		],
		other: [],
	});
	let set;
	transport.answers["frappe.client.set_value"] = (args) => void (set = args);
	changes.length = 0;
	const el = mount(t, ModelsPanel, {}, { boot: { default_model: "Big" } });
	await until(() => el.textContent.includes("Small"));
	const items = async (title) => {
		const menu = el.querySelector(`[aria-label='${title} settings']`).closest("[data-stub=Dropdown]");
		menu.firstChild.click();
		await nextTick();
		const shown = [...menu.querySelectorAll("[role=menuitem]")];
		menu.firstChild.click();
		await nextTick();
		return shown.map((b) => b.textContent);
	};
	assert.deepEqual(await items("Big"), ["Edit"]);
	assert.deepEqual(await items("Old"), ["Edit"]);
	assert.deepEqual(await items("Embed"), ["Edit"]);
	assert.deepEqual(await items("Small"), ["Set as default", "Edit"]);
	el.querySelector("[aria-label='Small settings']").click();
	await nextTick();
	el.querySelector("[role=menuitem]").click();
	await until(() => changes.length);
	assert.deepEqual(set, {
		doctype: "Flow Settings",
		name: "Flow Settings",
		fieldname: "default_model",
		value: "Small",
	});
	assert.deepEqual(changes, ["Flow Settings"]);

});

test("a key names its provider only by a prefix no other provider's keys share", async () => {
	const { detectService } = await loadModule("@framework/ui/components/FlowSettings/services.ts");
	assert.equal(detectService("sk-ant-api03-abc")?.id, "anthropic");
	assert.equal(detectService("sk-proj-abc")?.id, "openai");
	assert.equal(detectService(" AIzaSyabc")?.id, "gemini");
	// DeepSeek's keys are a bare sk-: the provider picked keeps them
	assert.equal(detectService("sk-0123456789abcdef"), null);
});
