import { readFile } from "node:fs/promises";
import { stripTypeScriptTypes } from "node:module";

import { compileScript, parse } from "vue/compiler-sfc";

// Compiles the page and the core screens it composes for DOM tests. Every other .vue
// file is a shallow stub carrying its name, and the modules that reach the site are
// fakes the tests drive. Run with --preserve-symlinks so the linked core resolves this
// app's Vue rather than its own copy.
const vue = import.meta.resolve("vue");
const moduleURL = (code) => `data:text/javascript;base64,${Buffer.from(code).toString("base64")}`;

// jsdom has no layout, so no scrollIntoView; a throw in a Vue watcher stalls every later test
if (globalThis.Element) Element.prototype.scrollIntoView ??= () => {};

const real = new Set([
	"FlowPage.vue",
	"App.vue",
	"RecordPage.vue",
	"RecordForm.vue",
	"PageHeader.vue",
	"AgentPicker.vue",
	"ChatPickers.vue",
	"AgentPalette.vue",
	"SkillPicker.vue",
	"SessionSidebar.vue",
	"SidebarPeek.vue",
	"ChatHeader.vue",
	"ChatHistory.vue",
	"ChatMenu.vue",
	"TitleField.vue",
	"ShareChat.vue",
	"MessageList.vue",
	"LoadingState.vue",
	"Composer.vue",
	"ModelButton.vue",
	"DocPanel.vue",
	"ModelRow.vue",
	"DeploymentName.vue",
	"FieldControl.vue",
	"CodeField.vue",
	"SettingsPage.vue",
	"RecordTable.vue",
	"ValueView.vue",
	"CreateView.vue",
	"ReadView.vue",
	"NamesView.vue",
	"CodeView.vue",
	"SnippetView.vue",
	"ResultView.vue",
	"DataView.vue",
	"ApiView.vue",
	"ArgsView.vue",
	"CodeBlock.vue",
]);
const stubs = new Map();
function stubURL(name) {
	if (!stubs.has(name))
		stubs.set(
			name,
			moduleURL(`
				import { h } from ${JSON.stringify(vue)}
				export default { render() { return h("div", { "data-stub": ${JSON.stringify(
					name
				)} }, this.$slots.default?.({})) } }
			`)
		);
	return stubs.get(name);
}

// frappe-ui's Button: its icon or label, then its suffix
const button = moduleURL(`
	import { h } from ${JSON.stringify(vue)}
	export const Button = {
		props: ["label", "loading", "disabled", "icon", "iconLeft", "variant", "size", "theme"],
		render() {
			const icon = this.icon ? h("span", { class: this.icon, "aria-hidden": "true" }) : this.$slots.icon?.()
			return h("button", { disabled: this.loading || this.disabled }, [
				icon ?? this.$slots.default?.() ?? this.label, this.$slots.suffix?.(),
			])
		},
	}
`);

// the app's calls to the site, which the tests answer
const transportURL = moduleURL(`
	export const calls = []
	export const answers = {}
	export const messages = {} // method → what the server says beside its answer
	export async function frappeRequest({ url, params, onServerMessages }) {
		const answer = await call(url, params)
		if (messages[url]) onServerMessages(messages[url])
		return answer
	}
	export async function call(method, args = {}) {
		calls.push([method, args])
		if (!(method in answers)) throw new Error("unexpected call: " + method)
		const answer = answers[method]
		return typeof answer === "function" ? answer(args) : answer
	}
	export async function uploadFile() { throw new Error("no uploads here") }
	export function deleteFile() {}
`);

const fakes = {
	"frappe-ui": moduleURL(`
		import { h } from ${JSON.stringify(vue)}
		const stub = (name) => ({ render() { return h("div", { "data-stub": name }) } })
		export const Dialogs = stub("Dialogs")
		export const ToastProvider = stub("ToastProvider")
		export const Badge = stub("Badge")
		export const Alert = { props: ["title"], render() { return h("div", { role: "status" }, this.$slots.title?.() ?? this.title) } }
		export { call, frappeRequest } from ${JSON.stringify(transportURL)}
		export const FormLabel = stub("FormLabel")
		export const FileUploader = stub("FileUploader")
		export const Switch = { props: ["modelValue"], emits: ["update:modelValue"], render() { return h("button", { "data-stub": "Switch", "aria-label": this.$attrs["aria-label"], onClick: () => this.$emit("update:modelValue", !this.modelValue) }) } }
		export const ErrorMessage = { props: ["message"], render() { return h("p", this.message) } }
		export const Avatar = stub("Avatar")
		// what the core's .vue imports were stubbed as: a named box around its default slot
		const box = (name) => ({ render() { return h("div", { "data-stub": name }, this.$slots.default?.({})) } })
		export const KeyboardShortcut = box("KeyboardShortcut")
		export const SidebarItem = box("SidebarItem")
		export const Spinner = box("Spinner")
		// the settings parts: their text and slots, without frappe-ui's scroll area
		export const SettingsHeader = {
			props: ["title", "description"],
			render() {
				return h("div", this.$slots.default?.() ?? [
					this.title && h("h2", this.title),
					this.description && h("p", this.description),
					this.$slots.actions?.(),
				])
			}
		}
		export const SettingsBody = { render() { return h("div", this.$slots.default?.()) } }
		export const SettingsRow = {
			props: ["title", "description"],
			render() { return h("div", [h("div", this.title), this.description && h("div", this.description), this.$slots.default?.()]) }
		}
		// a tooltip as its trigger alone
		export const Tooltip = { inheritAttrs: false, render() { return this.$slots.default?.() } }
		// a picker and a menu: the trigger, and the choices once it is clicked (a picker's once loaded)
		export const Combobox = {
			props: ["options", "loading"],
			emits: ["update:modelValue", "update:open"],
			data: () => ({ shown: false, query: "" }),
			render() {
				const toggle = () => { this.shown = !this.shown; this.$emit("update:open", this.shown) }
				// like frappe-ui's: a typed query keeps the options whose label holds it; a custom row
				// shows by its condition, labelled by its #item-<slot>, and runs its onClick
				const query = this.query
				const rows = (this.shown && !this.loading ? this.options || [] : []).flatMap(o => {
					if (o.type !== "custom")
						return o.label.toLowerCase().includes(query.toLowerCase())
							? [h("button", { role: "option", onClick: () => this.$emit("update:modelValue", o.value) }, o.label)]
							: []
					if (o.condition && !o.condition({ query })) return []
					const label = (o.slot && this.$slots["item-" + o.slot]?.({ item: o, query })) ?? o.label
					return [h("button", { role: "option", onClick: () => o.onClick({ query }) }, label)]
				})
				return h("div", { "data-stub": "Combobox" }, [
					h("div", { onClick: toggle }, this.$slots.trigger?.()),
					...(this.shown ? [h("input", { value: query, onInput: e => (this.query = e.target.value) })] : []),
					...rows,
				])
			}
		}
		// a menu: its trigger (either slot), and the options once it is clicked or held open
		export const Dropdown = {
			props: ["options", "open"],
			data: () => ({ shown: false }),
			render() {
				const trigger = this.$slots.trigger ?? this.$slots.default
				return h("div", { "data-stub": "Dropdown" }, [
					h("div", { onClick: () => (this.shown = !this.shown) }, trigger?.()),
					...((this.open ?? this.shown) ? this.options || [] : []).map(o => h("button", { role: "menuitem", onClick: o.onClick }, o.label)),
				])
			}
		}
		// a card over its trigger: the trigger, and the card once hovered or held open
		export const HoverCard = {
			props: ["open"],
			emits: ["update:open"],
			data: () => ({ shown: false }),
			render() {
				const hover = () => { this.shown = true; this.$emit("update:open", true) }
				return h("div", { "data-stub": "HoverCard" }, [
					h("div", { onMouseenter: hover }, this.$slots.trigger?.()),
					...((this.open ?? this.shown) ? [this.$slots.default?.()] : []),
				])
			}
		}
		export const TextInput = {
			props: ["modelValue"],
			emits: ["update:modelValue"],
			methods: { focus() { this.$el.focus() } },
			render() { return h("input", { value: this.modelValue, onInput: (e) => this.$emit("update:modelValue", e.target.value) }) },
		}
		// the sidebar's shortcuts: nothing to press in a test, each kept to say what it binds
		export const keyboardShortcuts = []
		export function useKeyboardShortcut(shortcut) { keyboardShortcuts.push(shortcut) }
		export const LoadingIndicator = stub("LoadingIndicator")
		export const LoadingText = { props: ["text"], render() { return h("div", { "data-stub": "LoadingText" }, this.text) } }
		export const ItemListRow = {
			props: ["as", "disabled"],
			render() { return h(this.as ?? "div", {}, [this.$slots.prefix?.(), this.$slots.default?.(), this.$slots.suffix?.()]) },
		}
		export const config = {}
		export function setConfig(key, value) { config[key] = value }
		export const Dialog = {
			props: ["open", "title"],
			render() { return this.open ? h("div", { role: "dialog", "aria-label": this.title }, [this.$slots.default?.(), this.$slots.actions?.()]) : null }
		}
		export const Select = {
			props: ["modelValue", "options"],
			emits: ["update:modelValue"],
			render() { return h("div", { "data-control": "select", "data-value": this.modelValue }, (this.options || []).map(o => h("button", { onClick: () => this.$emit("update:modelValue", o.value) }, o.label))) }
		}
		export { Button } from ${JSON.stringify(button)}
		export const FormControl = {
			props: ["modelValue", "options", "query", "type", "label", "filterable", "loading"],
			emits: ["update:modelValue", "update:query"],
			render() {
				const remote = ["combobox", "multiselect"].includes(this.type)
				// like frappe-ui's combobox, a loading control shows no options
				const options = this.loading ? [] : this.options || []
				return h("div", { "data-control": this.label || this.type }, [
					h("input", { value: remote ? this.query : this.modelValue, onInput: e => this.$emit(remote ? "update:query" : "update:modelValue", e.target.value) }),
					...options.map(o => h("button", { onClick: () => this.$emit("update:modelValue", o.value) }, o.label)),
				])
			}
		}
		export const toast = { shown: [], errors: [], warnings: [], warning(message) { this.warnings.push(message) }, success(message) { this.shown.push(message) }, error(message) { this.errors.push(message) } }
		export const dialog = {
			asked: [],
			danger(options) { this.asked.push(options) },
			prompt() {},
			confirm(options) { this.asked.push(options) },
		}
		export function useColorScheme() {}
	`),
	"frappe-ui/code-editor": moduleURL(`
		export const CodeEditor = { render() { return null } }
		export const CodeEditorContent = { render() { return null } }
		export const CodeKit = { configure() { return [] } }
	`),
	"frappe-ui/src/utils/dialog": moduleURL(`
		import { ref } from ${JSON.stringify(vue)}
		export const dialogs = ref([])
	`),
	"../api/frappe.js": transportURL,
	"../api/socket.js": moduleURL(`
		export const socket = {
			on() {}, off() {}, disconnect() {},
			emit(name, ...args) {
				const ack = args.at(-1)
				if (name === "flow:subscribe" && typeof ack === "function") ack({ subscribed: true })
			},
		}
		export function connectSocket() { return socket }
	`),
	// the island's entry: the mount records what it was given and, like the real one, installs
	// the router (which starts its first navigation) before it runs configure
	"@framework/ui/island": moduleURL(`
		import { createApp } from ${JSON.stringify(vue)}
		import { createMemoryHistory, createRouter } from ${JSON.stringify(import.meta.resolve("vue-router"))}
		export const mounts = []
		export async function mountVueIsland(el, options) {
			const router = createRouter({ history: options.history ?? createMemoryHistory(), routes: options.routes })
			const app = createApp({ render: () => null })
			app.use(router)
			options.configure?.(app)
			mounts.push({ el, options, router })
			return { shadow_root: { host: el }, update() {} }
		}
	`),
	"./index.css": moduleURL(""),
};
// the app's root modules reach the site through the same fake
fakes["./api/frappe.js"] = fakes["../api/frappe.js"];
fakes["../../api/frappe.js"] = fakes["../api/frappe.js"];
export const island = await import(fakes["@framework/ui/island"]);
export const transport = await import(fakes["../api/frappe.js"]);
export const { toast, dialog, keyboardShortcuts } = await import(fakes["frappe-ui"]);
// the core's dialogs (Rename, Delete), which a test fills in to see what they ask
export const coreDialog = dialog;

const compiled = new Map();
const COMPILED_CORE = new Set(["@flow/ui-core/chatMenu.js"]);
async function componentURL(url) {
	if (compiled.has(url.href)) return compiled.get(url.href);
	const source = await readFile(url, "utf8");
	let content = source;
	if (url.pathname.endsWith(".vue")) {
		const { descriptor } = parse(source, { filename: url.pathname });
		content = compileScript(descriptor, { id: url.pathname, inlineTemplate: true }).content;
		if (descriptor.scriptSetup?.lang === "ts") content = stripTypeScriptTypes(content);
	} else if (url.pathname.endsWith(".ts")) content = stripTypeScriptTypes(source);
	// static imports, bare ones (a stylesheet) and lazy import("…") calls
	const imports = [...content.matchAll(/\b(from\s+|import\(\s*|import\s+)["']([^"']+)["']/g)];
	for (const match of imports.reverse()) {
		const specifier = match[2];
		let resolved;
		if (specifier in fakes) resolved = fakes[specifier];
		// a stylesheet has nothing to run
		else if (specifier.endsWith(".css")) resolved = fakes["./index.css"];
		else if (specifier.endsWith(".vue")) {
			const name = specifier.split("/").pop();
			resolved = real.has(name)
				? await componentURL(targetURL(specifier, url))
				: stubURL(name.slice(0, -4));
		} else if (specifier.startsWith("."))
			// a relative module: compile it too, so its own .vue imports resolve; a TypeScript one
			// is imported without its extension
			resolved = await componentURL(
				targetURL(/\/[^/.]+$/.test(specifier) ? `${specifier}.ts` : specifier, url)
			);
		else if (targetURL(specifier, url).pathname.endsWith(".ts"))
			resolved = await componentURL(targetURL(specifier, url));
		else if (COMPILED_CORE.has(specifier))
			// a core module that opens frappe-ui's dialogs, compiled so it gets the fake
			resolved = await componentURL(targetURL(specifier, url));
		else resolved = targetURL(specifier, url).href;
		content =
			content.slice(0, match.index) +
			`${match[1]}${JSON.stringify(resolved)}` +
			content.slice(match.index + match[0].length);
	}
	const result = moduleURL(content);
	compiled.set(url.href, result);
	return result;
}

const targetURL = (specifier, from) =>
	specifier.startsWith(".") ? new URL(specifier, from) : new URL(import.meta.resolve(specifier));

export async function loadComponent(path) {
	return (await loadModule(path)).default;
}

// `path` is under this app's src/, or a package's own path such as "@framework/ui/…"
export async function loadModule(path) {
	const url = path.startsWith("@")
		? new URL(import.meta.resolve(path))
		: new URL(`../../src/${path}`, import.meta.url);
	return await import(await componentURL(url));
}
