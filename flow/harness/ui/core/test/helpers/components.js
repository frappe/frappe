import { readFile } from "node:fs/promises"

import { compileScript, parse } from "vue/compiler-sfc"

const vue = import.meta.resolve("vue")
const moduleURL = (code) => `data:text/javascript;base64,${Buffer.from(code).toString("base64")}`
const stubs = new Map()
// a stub carries its name so a test can see which widget the tree mounted
function stubURL(name) {
	if (!stubs.has(name))
		stubs.set(name, moduleURL(`
			import { h } from ${JSON.stringify(vue)}
			export default { render() { return h('div', { 'data-stub': ${JSON.stringify(name)} }, this.$slots.default?.()) } }
		`))
	return stubs.get(name)
}
// frappe-ui's command palette: while open, its query field, its rows as options and a way to close it
const palette = moduleURL(`
	import { h, inject, provide } from ${JSON.stringify(vue)}
	const piece = { render() { return this.$slots.default?.() } }
	export const CommandPalette = {
		props: ["open", "query"],
		emits: ["update:open", "update:query", "select"],
		setup(props, { slots, emit }) {
			provide("palette", { props, emit })
			return () => props.open ? h("div", { "data-stub": "CommandPalette" }, [
				slots.default?.(),
				h("button", { title: "Close search", onClick: () => emit("update:open", false) }),
			]) : null
		},
	}
	export const CommandPaletteInput = {
		inheritAttrs: false,
		setup() {
			const { props, emit } = inject("palette")
			return () => h("input", { "aria-label": "Search chats", value: props.query, onInput: (e) => emit("update:query", e.target.value) })
		},
	}
	export const CommandPaletteItem = {
		props: ["value"],
		setup(props, { slots }) {
			const { emit } = inject("palette")
			return () => h("button", { role: "option", onClick: () => emit("select", props.value) }, slots.default?.())
		},
	}
	export const CommandPaletteList = piece
	export const CommandPaletteGroup = piece
	export const CommandPaletteEmpty = { render: () => null }
`)
const dialogs = moduleURL(`import { ref } from ${JSON.stringify(vue)}; export const dialogs = ref([]); export const dialog = {}`)
// a test sets the dialog.* calls it expects, or opens one on the stack
export const { dialog, dialogs: dialogStack } = await import(dialogs)
// frappe-ui's Dropdown as its trigger, and its options, groups flattened, once it is clicked or held open
const dropdown = moduleURL(`
	import { h, ref } from ${JSON.stringify(vue)}
	export default {
		props: ["options", "open"],
		setup(props, { slots }) {
			const shown = ref(false)
			return () => h("div", { "data-stub": "Dropdown" }, [
				h("div", { onClick: () => (shown.value = !shown.value) }, slots.trigger?.()),
				...((props.open ?? shown.value) ? props.options ?? [] : []).flatMap((o) => o.options ?? [o]).map((o) =>
					h("button", { role: "menuitem", "data-description": o.description, disabled: o.disabled, onClick: o.onClick }, o.label)),
			])
		},
	}
`)
// frappe-ui's SidebarItem split as it is: the row takes class, style and listeners, its button the
// click and every other attribute, and the suffix sits beside the button, outside its click
const sidebarItem = moduleURL(`
	import { h } from ${JSON.stringify(vue)}
	export default {
		inheritAttrs: false,
		props: ["active", "label", "icon", "onClick"],
		setup(props, { attrs, slots }) {
			const rowAttr = (key) => key === "class" || key === "style" || /^on[A-Z]/.test(key)
			const split = (row) => Object.fromEntries(Object.entries(attrs).filter(([key]) => rowAttr(key) === row))
			return () => h("div", { "data-stub": "SidebarItem", ...split(true) }, [
				h("button", { type: "button", ...split(false), onClick: props.onClick }, [slots.prefix?.(), slots.default?.()]),
				slots.suffix?.(),
			])
		},
	}
`)
// frappe-ui's HoverCard as its trigger, and its card while open; a hover asks to open or close it
const hoverCard = moduleURL(`
	import { h } from ${JSON.stringify(vue)}
	export default {
		props: ["open"],
		emits: ["update:open"],
		setup(props, { slots, emit }) {
			return () => h("div", {
				"data-stub": "HoverCard",
				onPointerenter: () => emit("update:open", true),
				onPointerleave: () => emit("update:open", false),
			}, [slots.trigger?.(), props.open ? h("div", { "data-card": "" }, slots.default?.()) : null])
		},
	}
`)
// reka's dialog pieces: the root shows its content while open, and its close asks it to close; a
// tooltip provider as its content alone
const reka = moduleURL(`
	import { h, inject, provide } from ${JSON.stringify(vue)}
	const close = Symbol("close")
	export const TooltipProvider = { setup: (props, { slots }) => () => slots.default?.() }
	export const DialogRoot = {
		props: ["open"],
		emits: ["update:open"],
		setup(props, { slots, emit }) {
			provide(close, () => emit("update:open", false))
			return () => (props.open ? slots.default?.() : null)
		},
	}
	export const DialogPortal = { setup: (props, { slots }) => () => slots.default?.() }
	export const DialogContent = { setup: (props, { slots }) => () => h("div", { role: "dialog" }, slots.default?.()) }
	export const DialogTitle = { props: ["as"], setup: (props, { slots }) => () => h(props.as ?? "h2", slots.default?.()) }
	export const DialogClose = {
		setup(props, { slots }) {
			const done = inject(close)
			return () => h("button", { onClick: done }, slots.default?.())
		},
	}
`)
// monaco can't run under jsdom: the editor's lazy import gets the test's fake instead
const monaco = moduleURL("export const monaco = globalThis.monaco")
// frappe-ui's color scheme as a plain ref: Node won't strip the types of its TypeScript in node_modules
const colorScheme = moduleURL(`
	import { ref } from ${JSON.stringify(vue)}
	const colorScheme = ref("system")
	export const useColorScheme = () => ({ colorScheme, setColorScheme: (scheme) => (colorScheme.value = scheme) })
`)
// the web app's one import of the core package, minus the .vue files Node can't load
const uiCore = moduleURL(`
	export { DaemonClient } from ${JSON.stringify(new URL("../../src/client.js", import.meta.url).href)}
	export { createFlowStore } from ${JSON.stringify(new URL("../../src/store.js", import.meta.url).href)}
	export { default as FlowChat } from ${JSON.stringify(stubURL("FlowChat"))}
	export { default as LoadingState } from ${JSON.stringify(stubURL("LoadingState"))}
`)
// frappe-ui's settings pieces as slot-rendering stubs that keep their tab value
const settingsPieces = moduleURL(`
	import { h } from ${JSON.stringify(vue)}
	const piece = (name, tag = "div") => ({
		props: ["value", "open", "tab", "size", "keyboardShortcut"],
		render() {
			return h(tag, { "data-stub": name, "data-value": this.value }, [this.$slots.label?.(), this.$slots.prefix?.(), this.$slots.default?.()])
		},
	})
	export const SettingsDialog = piece("SettingsDialog")
	export const SettingsSidebar = piece("SettingsSidebar")
	export const SettingsNavGroup = piece("SettingsNavGroup")
	export const SettingsNavItem = piece("SettingsNavItem", "button")
	export const SettingsContent = piece("SettingsContent")
	export const SettingsPanel = piece("SettingsPanel")
`)
// frappe-ui form widgets as bare inputs: enough to tick, type and click in a test
const widgets = moduleURL(`
	import { h } from ${JSON.stringify(vue)}
	const text = (tag) => ({
		props: ["modelValue"],
		emits: ["update:modelValue"],
		// as frappe-ui's fields expose it
		methods: { focus() { this.$el.focus() } },
		computed: { inputElement() { return this.$el } },
		render() {
			return h(tag, { value: this.modelValue, onInput: (e) => this.$emit("update:modelValue", e.target.value) })
		},
	})
	export const TextInput = text("input")
	export const Textarea = text("textarea")
	export const Checkbox = {
		props: ["modelValue", "disabled"],
		emits: ["update:modelValue"],
		render() {
			return h("input", {
				type: "checkbox",
				checked: this.modelValue,
				disabled: this.disabled,
				onChange: (e) => this.$emit("update:modelValue", e.target.checked),
			})
		},
	}
	export const Badge = {
		props: ["label", "theme", "variant", "size"],
		render() {
			return h("span", { "data-stub": "Badge" }, this.$slots.default?.() ?? this.label)
		},
	}
	export const Avatar = {
		props: ["label", "image", "size"],
		render() {
			return h("span", { "data-stub": "Avatar" }, this.label)
		},
	}
	// its slots and icon in frappe-ui's order
	export const Button = {
		props: ["label", "disabled", "icon", "iconLeft", "variant", "size", "theme"],
		render() {
			const icon = this.icon ? h("span", { class: this.icon, "aria-hidden": "true" }) : this.$slots.icon?.()
			const prefix = this.iconLeft ? h("span", { class: this.iconLeft, "aria-hidden": "true" }) : this.$slots.prefix?.()
			return h("button", { disabled: this.disabled }, [prefix, icon ?? this.$slots.default?.() ?? this.label, this.$slots.suffix?.()])
		},
	}
	export const Select = { ...text("select"), props: ["modelValue", "options"] }
	// open, its body and actions; closing emits close, as frappe-ui's does
	export const Dialog = {
		props: ["open", "title", "size"],
		emits: ["update:open", "close"],
		watch: { open(now) { if (!now) this.$emit("close") } },
		render() {
			return this.open ? h("div", { role: "dialog", "aria-label": this.title }, [this.$slots.default?.(), this.$slots.actions?.()]) : null
		},
	}
`)
// the frappe-ui root's pieces ui-core takes from it: a tooltip as its trigger alone, and shortcuts
// that a test presses through the component's own handlers
// no host target in a test: a dialog renders where it is
const portalTarget = moduleURL(`
	import { computed } from ${JSON.stringify(vue)}
	export const usePortalTarget = () => computed(() => undefined)
`)
const frappeUI = moduleURL(`
	export const Tooltip = { inheritAttrs: false, render() { return this.$slots.default?.() } }
	export function useKeyboardShortcut() {}
	export * from ${JSON.stringify(widgets)}
	export * from ${JSON.stringify(settingsPieces)}
	export { useColorScheme } from ${JSON.stringify(colorScheme)}
	export { usePortalTarget } from ${JSON.stringify(portalTarget)}
	export { dialog } from ${JSON.stringify(dialogs)}
	export { default as Dropdown } from ${JSON.stringify(dropdown)}
	export { default as HoverCard } from ${JSON.stringify(hoverCard)}
	export { default as SidebarItem } from ${JSON.stringify(sidebarItem)}
	export { default as Breadcrumbs } from ${JSON.stringify(stubURL("Breadcrumbs"))}
	export { default as Dialogs } from ${JSON.stringify(stubURL("Dialogs"))}
	export { default as KeyboardShortcut } from ${JSON.stringify(stubURL("KeyboardShortcut"))}
	export { default as Spinner } from ${JSON.stringify(stubURL("Spinner"))}
`)
const components = new Set([
	"Composer.vue", "ToolStep.vue", "ToolGroup.vue", "ApprovalCard.vue", "MessageList.vue", "ModelButton.vue",
	"SettingsDialog.vue", "SettingsPage.vue", "UserBubble.vue", "TurnFold.vue", "ThinkingBlock.vue", "ThoughtStep.vue",
	"SubagentView.vue", "TranscriptDialog.vue", "WorkspacePanel.vue", "FilesBar.vue", "FileTree.vue", "LoadingState.vue", "AddToChat.vue",
	"EditorView.vue", "ChatMenu.vue", "PresetButton.vue", "SuggestedReplies.vue", "ChatHistory.vue", "TitleField.vue", "KeyButton.vue",
	"ChatSearch.vue",
])
const compiled = new Map()

// Compile the real templates for DOM tests; unrelated child widgets are shallow
// stubs. File URLs keep normal JS imports on Node's shared module/Vue instance.
async function componentURL(url) {
	if (compiled.has(url.href)) return compiled.get(url.href)
	const source = await readFile(url, "utf8")
	let content = source
	if (url.pathname.endsWith(".vue")) {
		const { descriptor } = parse(source, { filename: url.pathname })
		content = compileScript(descriptor, { id: url.pathname, inlineTemplate: true }).content
	}
	const imports = [...content.matchAll(/\bfrom\s+["']([^"']+)["']/g)]
	for (const match of imports.reverse()) {
		const specifier = match[1]
		let resolved
		if (specifier === "reka-ui") {
			resolved = reka
		} else if (specifier.endsWith(".vue")) {
			const name = specifier.split("/").pop()
			resolved = components.has(name) ? await componentURL(new URL(specifier, url)) : stubURL(name.slice(0, -4))
		} else if (specifier === "../chatMenu.js") {
			// it opens frappe-ui's dialogs: compiled, so it gets the fake
			resolved = await componentURL(new URL(specifier, url))
		} else if (specifier === "frappe-ui/src/utils/dialog") {
			resolved = dialogs
		} else if (specifier === "frappe-ui/experimental") {
			resolved = palette
		} else if (specifier === "frappe-ui") {
			resolved = frappeUI
		} else if (specifier === "@flow/ui-core") {
			resolved = uiCore
		} else {
			resolved = specifier.startsWith(".") ? new URL(specifier, url).href : import.meta.resolve(specifier)
		}
		content = content.slice(0, match.index) + `from ${JSON.stringify(resolved)}` + content.slice(match.index + match[0].length)
	}
	content = content.replaceAll('import("../monaco.js")', `import(${JSON.stringify(monaco)})`)
	const result = moduleURL(content)
	compiled.set(url.href, result)
	return result
}

export async function loadComponent(name, url = new URL(`../../src/components/${name}.vue`, import.meta.url)) {
	return (await import(await componentURL(url))).default
}
