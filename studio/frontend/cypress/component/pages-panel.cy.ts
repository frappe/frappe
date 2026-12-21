import { pinia } from "../support/component"

import { h } from "vue"
import { setActivePinia } from "pinia"
import { createMemoryHistory, createRouter } from "vue-router"
// @ts-ignore
import { FrappeUIProvider, resourcesPlugin } from "frappe-ui"

import "@/runtime/setupFrappeUIResource"
import PagesPanel from "@/components/PagesPanel.vue"
import useStudioStore from "@/stores/studioStore"
import type { StudioPage } from "@/runtime/types/Studio/StudioPage"

const APP_NAME = "cypress-pages-panel"
const PRE_LOGIN_FETCHES = ["frappe.client.get_list", "frappe.client.get"]

describe("pages panel", () => {
	let store: ReturnType<typeof useStudioStore>
	let aboutPage: StudioPage
	let contactPage: StudioPage

	// the app's auto-loaded resources fetch on import, before the spec has logged in
	before(() => {
		Cypress.on("uncaught:exception", (error) => !PRE_LOGIN_FETCHES.some((url) => error.message.includes(url)))
	})

	after(() => {
		cy.login()
		cy.remove_doc("Studio App", APP_NAME, true)
	})

	beforeEach(() => {
		setActivePinia(pinia)
		cy.viewport(1400, 900)
		store = useStudioStore()
		cy.login()
		cy.intercept("/api/method/run_doc_method").as("docMethod")
		cy.remove_doc("Studio App", APP_NAME, true)
		cy.insert_doc("Studio App", { app_name: APP_NAME, app_title: "Cypress Pages Panel" })
		cy.insert_doc("Studio Page", { studio_app: APP_NAME, page_title: "About", published: 1 }).then(
			(page) => (aboutPage = page),
		)
		cy.insert_doc("Studio Page", { studio_app: APP_NAME, page_title: "Contact", published: 1 }).then(
			(page) => (contactPage = page),
		)
		cy.wrap(null).then(() => store.setApp(APP_NAME))
		// loading a page sets up its script and data sources, which can outlast the default timeout
		cy.wrap(null).then({ timeout: 15000 }, () => store.setPage(aboutPage.name))
		const router = createRouter({
			history: createMemoryHistory(),
			routes: [{ path: "/app/:appID/:pageID", name: "StudioPage", component: { render: () => null } }],
		})
		// the provider renders confirm dialogs, as App.vue does
		const WithProvider = { render: () => h(FrappeUIProvider, null, () => h(PagesPanel)) }
		cy.then(() => cy.mount(WithProvider, { global: { plugins: [pinia, resourcesPlugin, router] } }))
	})

	it("unpublishes the page of the row, not the open page", () => {
		cy.contains(".group", "Contact").find("button").click({ force: true })
		cy.contains("[role=menuitem]", "Unpublish").click()
		cy.contains("[role=dialog]", "Contact").contains("button", "Confirm").click()
		cy.wait("@docMethod")
		cy.get_doc("Studio Page", contactPage.name).its("data.published").should("eq", 0)
		cy.get_doc("Studio Page", aboutPage.name).its("data.published").should("eq", 1)
	})
})
