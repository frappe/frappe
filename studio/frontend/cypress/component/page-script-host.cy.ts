import { pinia } from "../support/component"

import { setActivePinia } from "pinia"
import {
	defineComponent,
	getCurrentInstance,
	h,
	nextTick,
	onMounted,
	onScopeDispose,
	onUnmounted,
	reactive,
	ref,
	watch,
} from "vue"

import { usePageScope } from "@/runtime/stores/codeStore"
import PageScriptHost from "@/runtime/components/PageScriptHost.vue"
import AppComponent from "@/runtime/components/AppComponent.vue"
import { registerGlobalComponents } from "@/runtime/globals"
import { getBlockInstance } from "@/runtime/utils/serializer"
import type { StudioPage } from "@/runtime/types/Studio/StudioPage"

const page = { name: "probe-page", script: "" } as StudioPage

async function installPageScript(setup: unknown) {
	const scope = usePageScope()
	await scope.loadPageScript(page)
	scope.applyPageScriptHotUpdate(page.name, setup)
	return scope
}

const hostMounted = ref(true)

function mountHost(slot?: () => any) {
	hostMounted.value = true
	const scope = usePageScope()
	return cy.mount(
		defineComponent({
			setup: () => () =>
				hostMounted.value
					? h(PageScriptHost, { key: scope.pageScriptVersion }, slot ? { default: slot } : undefined)
					: null,
		}),
		{ global: { plugins: [pinia, { install: registerGlobalComponents }] } },
	)
}

async function unmountHost() {
	hostMounted.value = false
	await nextTick()
}

const pageBody = () => h("div", { "data-cy": "page" }, "page body")

describe("page script host", () => {
	beforeEach(() => setActivePinia(pinia))
	afterEach(() => {
		hostMounted.value = false
		usePageScope().teardownPage()
	})

	it("cleans up the script's hooks, scopes and watchers when the host unmounts", () => {
		const source = ref(0)
		let unmountedRan = false
		let disposed = false
		let fired = 0
		cy.wrap(
			installPageScript(() => {
				onUnmounted(() => (unmountedRan = true))
				onScopeDispose(() => (disposed = true))
				watch(source, () => fired++)
				return {}
			}),
		)
		mountHost()

		cy.wrap(null).then(async () => {
			source.value = 1
			await nextTick()
		})
		cy.then(() => {
			expect(unmountedRan, "onUnmounted ran while still mounted").to.be.false
			expect(disposed, "disposed while still mounted").to.be.false
			expect(fired, "watcher did not fire while mounted").to.equal(1)
		})

		cy.wrap(null).then(unmountHost)
		cy.wrap(null).then(async () => {
			source.value = 2
			await nextTick()
		})
		cy.then(() => {
			expect(unmountedRan, "onUnmounted ran").to.be.true
			expect(disposed, "onScopeDispose ran").to.be.true
			expect(fired, "watcher outlived the page").to.equal(1)
		})
	})

	it("stops the script when the page is torn down", () => {
		const source = ref(0)
		let fired = 0
		cy.wrap(installPageScript(() => (watch(source, () => fired++), {})))
		mountHost()

		cy.wrap(null).then(async () => {
			usePageScope().teardownPage()
			await nextTick()
			source.value = 1
			await nextTick()
		})
		cy.then(() => expect(fired, "watcher outlived the page").to.equal(0))
	})

	it("runs a changed script in a new instance and tears the old one down", () => {
		const ran: string[] = []
		cy.wrap(installPageScript(() => (ran.push("first"), onUnmounted(() => ran.push("first torn down")), {})))
		mountHost()

		cy.wrap(null).then(async () => {
			usePageScope().applyPageScriptHotUpdate(page.name, () => (ran.push("second"), {}))
			await nextTick()
		})
		cy.then(() => {
			expect(ran, "the new script ran").to.include("second")
			expect(ran, "the old instance was torn down").to.include("first torn down")
		})
	})

	it("runs setup in a component and renders once with its bindings in place", () => {
		const scope = usePageScope()
		cy.spy(console, "error").as("consoleError")
		// the script has not loaded, so a name it will return is not a mistake yet
		scope.evaluateDynamicValues("{{ title }}")
		cy.get("@consoleError").should("not.have.been.called")
		const renders: string[] = []
		let hadInstance = false
		let mountedRan = false
		cy.wrap(
			installPageScript(() => {
				hadInstance = Boolean(getCurrentInstance())
				onMounted(() => (mountedRan = true))
				return { title: "now" }
			}),
		)
		mountHost(() => {
			renders.push(String(scope.pageScriptBindings.title))
			return h("div", { "data-cy": "page" }, String(scope.pageScriptBindings.title))
		})

		cy.get("[data-cy=page]").should("have.text", "now")
		cy.then(() => {
			expect(hadInstance, "setup saw a component instance").to.be.true
			expect(mountedRan, "onMounted ran").to.be.true
			expect(renders, "the page rendered before its bindings").to.deep.equal(["now"])
			expect(scope.evaluateDynamicValues("{{ title }}")).to.equal("now")
			scope.evaluateDynamicValues("{{ missing }}")
			scope.evaluateDynamicValues("{{ missing }}")
		})
		cy.get("@consoleError").should("have.been.calledOnce")
	})

	it("syncs a control with a field of a reactive object the script returns", () => {
		const scope = usePageScope()
		const form = reactive({ leave_type: "", "postal-code": "411001", dates: ["2026-12-21"] })
		const draft = reactive<Record<string, string>>({})
		const count = ref(42)
		const input = (componentId: string, name: string) =>
			getBlockInstance({
				componentName: "TextInput",
				componentId,
				componentProps: { modelValue: { $type: "variable", name } },
			})
		const blocks = [
			input("leave-type", "form.leave_type"),
			input("reason", "draft.reason"),
			input("postal-code", 'form["postal-code"]'),
			input("from-date", "form.dates.0"),
			input("count-label", "count.label"),
		]
		cy.wrap(installPageScript(() => ({ form, draft, count })))
		mountHost(() =>
			h(
				"div",
				blocks.map((block) => h(AppComponent, { block })),
			),
		)

		cy.get("input").first().type("Casual Leave")
		cy.get("input").eq(1).type("Family event")
		cy.get("input").eq(2).should("have.value", "411001").clear().type("560001")
		cy.get("input").eq(3).should("have.value", "2026-12-21").clear().type("2026-12-22")
		cy.get("input").eq(4).type("Total")
		cy.then(() => {
			expect(form.leave_type).to.equal("Casual Leave")
			expect(draft.reason, "a field the object did not have yet").to.equal("Family event")
			expect(form["postal-code"], "a key in brackets").to.equal("560001")
			expect(form.dates[0], "a dot path that the Variables menu saves").to.equal("2026-12-22")
			expect(count.value, "a field of a number").to.equal(42)
			expect(scope.variables).not.to.have.any.keys("form", "draft", 'form["postal-code"]')
			form.leave_type = "Sick Leave"
		})
		cy.get("input").first().should("have.value", "Sick Leave")
	})

	it("holds the page back until an async setup resolves", () => {
		let finishSetup: (bindings: any) => void = () => {}
		cy.wrap(installPageScript(() => new Promise((resolve) => (finishSetup = resolve))))
		mountHost(pageBody)

		cy.get("[data-cy=page]").should("not.exist")
		cy.then(() => {
			expect(usePageScope().pageScriptReady, "ready before the setup resolved").to.be.false
			finishSetup({ title: "ready" })
		})
		cy.get("[data-cy=page]").should("exist")
		cy.then(() => expect(usePageScope().pageScriptBindings.title).to.equal("ready"))
	})

	it("ignores bindings from a script that was replaced while it was still running", () => {
		let finishFirst: (bindings: any) => void = () => {}
		cy.wrap(installPageScript(() => new Promise((resolve) => (finishFirst = resolve))))
		mountHost()

		cy.wrap(null).then(async () => {
			usePageScope().applyPageScriptHotUpdate(page.name, () => ({ from: "second" }))
			await nextTick()
			finishFirst({ from: "first" })
			await nextTick()
		})
		cy.then(() => expect(usePageScope().pageScriptBindings.from).to.equal("second"))
	})

	it("reports a setup that throws and still renders the page", () => {
		cy.wrap(
			installPageScript(() => {
				throw new Error("boom")
			}),
		)
		mountHost(pageBody)

		cy.get("[data-cy=page]").should("exist")
		cy.then(() => expect(usePageScope().pageScriptError).to.include("boom"))
	})
})
