import { pinia } from "../support/component"

import { setActivePinia } from "pinia"
import { nextTick } from "vue"

import "@/runtime/setupFrappeUIResource"
import useCodeStore, { usePageScope } from "@/runtime/stores/codeStore"
import type { Resource } from "@/runtime/types/Studio/StudioResource"
import type { StudioPage } from "@/runtime/types/Studio/StudioPage"
import type { Variable } from "@/runtime/types/Studio/StudioPageVariable"

// Assertions only rely on the Administrator and Guest users every site has
const page = { name: "page-1" } as StudioPage
const ADMINISTRATOR = { name: "Administrator", full_name: "Administrator" }

// a saved Studio Page Resource row: JSON columns come back as strings
function listResource(overrides: Record<string, any> = {}): Resource {
	return {
		resource_name: "users",
		resource_type: "Document List",
		document_type: "User",
		fields: JSON.stringify(["name", "full_name"]),
		filters: JSON.stringify({ name: "Administrator" }),
		limit: 5,
		sort_field: "",
		sort_order: "",
		auto: true,
		...overrides,
	} as Resource
}

function documentResource(overrides: Record<string, any>): Resource {
	return {
		resource_name: "user",
		resource_type: "Document",
		document_type: "User",
		auto: true,
		...overrides,
	} as Resource
}

function variable(variable_name: string, variable_type: string, initial_value: any): Variable {
	return { name: variable_name, variable_name, variable_type, initial_value }
}

async function loadPage(resources: Resource[], variables: Variable[] = []) {
	const pageScope = usePageScope()
	await pageScope.setPageVariables(page, variables)
	await pageScope.setPageResources(page, resources)
	return pageScope
}

function expectLookupFailure() {
	const resource = documentResource({
		fetch_document_using_filters: true,
		filters: JSON.stringify({ first_name: "Administrator" }),
	})
	cy.then(() =>
		loadPage([resource]).then(
			() => "loaded",
			() => "rejected",
		),
	).should("equal", "rejected")
}

const waitForResponse = (alias: string) =>
	cy.wait(alias).then((interception) => {
		expect(interception.response?.statusCode).to.equal(200)
		return interception
	})
const requestBody = (alias: string) => waitForResponse(alias).its("request.body")
const requestURL = (alias: string) => waitForResponse(alias).its("request.url")
// a list request sends its fields and filters as JSON in the query string
const listQuery = (alias: string) =>
	waitForResponse(alias)
		.its("request.query")
		.then((query: Record<string, any>) => ({
			...query,
			fields: JSON.parse(query.fields),
			filters: query.filters && JSON.parse(query.filters),
		}))

describe("data source fetching", () => {
	beforeEach(() => {
		setActivePinia(pinia)
		cy.login()
		cy.intercept(/\/api\/v2\/document\/User(\?|$)/).as("getList")
		cy.intercept(/\/api\/v2\/document\/User\/[^/?]+$/).as("getDoc")
		useCodeStore().usesDataSourceV2 = true
	})

	afterEach(() => usePageScope().teardownPage())

	describe("Document List", () => {
		it("fetches the saved fields, filters, sort and limit", () => {
			cy.wrap(loadPage([listResource({ sort_field: "creation", sort_order: "DESC" })]))

			listQuery("@getList").should((query) => {
				expect(query.fields).to.deep.equal(["name", "full_name"])
				expect(query.filters).to.deep.equal({ name: "Administrator" })
				expect(query.order_by).to.equal("creation DESC")
				expect(query.limit).to.equal("5")
			})
		})

		it("fetches all fields when none are saved", () => {
			cy.wrap(loadPage([listResource({ fields: "[]" })])).then((pageScope: any) => {
				listQuery("@getList").its("fields").should("deep.equal", ["*"])
				cy.wrap(pageScope.resources)
					.its("users.data.0")
					.should("include.keys", ["name", "email", "user_type"])
			})
		})

		it("does not fetch until asked when auto fetch is off", () => {
			cy.wrap(loadPage([listResource({ auto: false })])).then((pageScope: any) => {
				cy.get("@getList.all").should("have.length", 0)
				cy.then(() => pageScope.resources.users.reload())
				waitForResponse("@getList")
				cy.wrap(pageScope.resources).its("users.data").should("deep.equal", [ADMINISTRATOR])
			})
		})

		it("runs the transform on fetched rows", () => {
			const transform = "function transform(data) { return data.map((user) => user.full_name.toUpperCase()) }"
			cy.wrap(loadPage([listResource({ transform })])).then((pageScope: any) => {
				waitForResponse("@getList")
				cy.wrap(pageScope.resources).its("users.data").should("deep.equal", ["ADMINISTRATOR"])
			})
		})

		it("evaluates dynamic filters and refetches when a variable changes", () => {
			const filters = JSON.stringify({
				name: ["in", ["Administrator", "Guest"]],
				user_type: "{{ userType }}",
			})
			const variables = [variable("userType", "String", '"System User"')]

			cy.wrap(loadPage([listResource({ filters })], variables)).then((pageScope: any) => {
				listQuery("@getList").its("filters.user_type").should("equal", "System User")
				cy.wrap(pageScope.resources).its("users.data").should("deep.equal", [ADMINISTRATOR])

				cy.then(() => {
					pageScope.variables.userType = "Website User"
					return nextTick()
				})
				listQuery("@getList").its("filters.user_type").should("equal", "Website User")
				cy.wrap(pageScope.resources)
					.its("users.data")
					.should("deep.equal", [{ name: "Guest", full_name: "Guest" }])
			})
		})

		it("drops a dynamic filter whose value is empty", () => {
			const filters = JSON.stringify({ name: "Administrator", user_type: "{{ userType }}" })
			cy.wrap(loadPage([listResource({ filters })], [variable("userType", "Object", "null")]))
			listQuery("@getList").its("filters").should("deep.equal", { name: "Administrator" })
		})
	})

	describe("API Resource", () => {
		it("calls the method with evaluated params", () => {
			cy.intercept("/api/v2/method/frappe.client.get_count*").as("getCount")
			const resource = {
				resource_name: "userCount",
				resource_type: "API Resource",
				url: "/api/method/frappe.client.get_count",
				method: "POST",
				// only top-level params are evaluated
				params: JSON.stringify({ doctype: "{{ doctypeName }}", filters: { name: "Administrator" } }),
				auto: true,
			} as Resource

			cy.wrap(loadPage([resource], [variable("doctypeName", "String", '"User"')])).then((pageScope: any) => {
				requestBody("@getCount").should("deep.equal", {
					doctype: "User",
					filters: { name: "Administrator" },
				})
				cy.wrap(pageScope.resources).its("userCount.data").should("equal", 1)
			})
		})

		it("loads for a changed binding after a script submitted other params", () => {
			cy.intercept("/api/v2/method/frappe.client.get_count*").as("getCount")
			const resource = {
				resource_name: "userCount",
				resource_type: "API Resource",
				url: "frappe.client.get_count",
				method: "GET",
				params: JSON.stringify({ doctype: "{{ doctypeName }}" }),
				auto: true,
			} as Resource

			cy.wrap(loadPage([resource], [variable("doctypeName", "String", '"User"')])).then((pageScope: any) => {
				requestURL("@getCount").should("include", "doctype=User")
				cy.then(() => pageScope.resources.userCount.submit({ doctype: "Role" }))
				requestURL("@getCount").should("include", "doctype=Role")
				cy.then(() => pageScope.setValueInVariable("doctypeName", "DocType"))
				requestURL("@getCount").should("include", "doctype=DocType")
			})
		})

		it("calls a URL with an origin as saved", () => {
			const url = `${window.location.origin}/api/v2/method/frappe.ping`
			cy.intercept(`${url}*`).as("ping")
			const resource = { resource_name: "ping", resource_type: "API Resource", url, method: "GET", auto: true } as Resource

			cy.wrap(loadPage([resource])).then((pageScope: any) => {
				requestURL("@ping").should("include", url)
				cy.wrap(pageScope.resources).its("ping.data").should("equal", "pong")
			})
		})
	})

	it("does not run a success script after the page closed", () => {
		const loaded: string[] = []
		cy.window().then((win: any) => (win.recordLoaded = (name: string) => loaded.push(name)))
		cy.intercept(/\/api\/v2\/document\/User\?/, { body: { data: [ADMINISTRATOR] }, delay: 300 }).as("slowList")
		cy.intercept(/\/api\/v2\/method\/frappe\.ping/, { body: { data: "pong" }, delay: 300 }).as("slowPing")
		const on_success = (name: string) => `function onSuccess() { window.recordLoaded("${name}") }`
		const resources = [
			listResource({ on_success: on_success("list") }),
			{ resource_name: "ping", resource_type: "API Resource", url: "frappe.ping", method: "GET", auto: true, on_success: on_success("api") } as Resource,
		]
		cy.wrap(loadPage(resources)).then((pageScope: any) => pageScope.teardownPage())
		cy.wait(["@slowList", "@slowPing"])
		cy.wait(100).then(() => expect(loaded).to.deep.equal([]))
	})

	it("does not add the data sources of a page that closed while they loaded", () => {
		cy.intercept("POST", "/api/method/frappe.client.get_list", { body: { message: [listResource()] }, delay: 300 }).as(
			"savedResources",
		)
		const pageScope: any = usePageScope()
		cy.then(() => {
			pageScope.setPageResources(page)
			pageScope.teardownPage()
		})
		cy.wait("@savedResources")
		cy.wait(200)
		cy.get("@getList.all").should("have.length", 0)
	})

	describe("Document", () => {
		it("fetches the saved document", () => {
			cy.wrap(loadPage([documentResource({ document_name: "Administrator" })])).then((pageScope: any) => {
				requestURL("@getDoc").should("match", /\/User\/Administrator$/)
				cy.wrap(pageScope.resources).its("user.doc.user_type").should("equal", "System User")
			})
		})

		it("uses a name filter as the document name without a lookup", () => {
			const resource = documentResource({
				fetch_document_using_filters: true,
				filters: JSON.stringify({ name: "{{ userId }}" }),
			})

			cy.wrap(loadPage([resource], [variable("userId", "String", '"Guest"')])).then((pageScope: any) => {
				requestURL("@getDoc").should("match", /\/User\/Guest$/)
				cy.wrap(pageScope.resources).its("user.doc.user_type").should("equal", "Website User")
				cy.get("@getList.all").should("have.length", 0)
			})
		})

		it("accepts a number in a name filter", () => {
			cy.intercept(/\/api\/v2\/document\/User\/5$/, { body: { data: { name: 5, full_name: "Five" } } })
			const resource = documentResource({
				fetch_document_using_filters: true,
				filters: JSON.stringify({ name: ["=", "{{ userId }}"] }),
			})
			cy.wrap(loadPage([resource], [variable("userId", "Number", 5)])).then((pageScope: any) => {
				cy.wrap(pageScope.resources).its("user.doc.full_name").should("equal", "Five")
			})
		})

		it("does not run the success script of a replaced document", () => {
			const loaded: string[] = []
			cy.window().then((win: any) => (win.recordLoaded = (name: string) => loaded.push(name)))
			cy.intercept(/\/api\/v2\/document\/User\/Guest$/, { body: { data: { name: "Guest" } }, delay: 500 })
			const resource = documentResource({
				fetch_document_using_filters: true,
				filters: JSON.stringify({ name: "{{ userId }}" }),
				on_success: "function onSuccess(doc) { window.recordLoaded(doc.name) }",
			})
			cy.wrap(loadPage([resource], [variable("userId", "String", '"Guest"')])).then((pageScope: any) => {
				pageScope.setValueInVariable("userId", "Administrator")
				cy.wait(1000).then(() => expect(loaded).to.deep.equal(["Administrator"]))
			})
		})

		it("does not run the success script of a document while its replacement is looked up", () => {
			const loaded: string[] = []
			cy.window().then((win: any) => (win.recordLoaded = (name: string) => loaded.push(name)))
			cy.intercept(/\/api\/v2\/document\/User\?/, (request) => {
				const slow = request.url.includes("Guest")
				request.reply({ body: { data: [{ name: slow ? "Guest" : "Administrator" }] }, delay: slow ? 600 : 0 })
			})
			cy.intercept(/\/api\/v2\/document\/User\/Administrator$/, { body: { data: { name: "Administrator" } }, delay: 300 })
			const resource = documentResource({
				fetch_document_using_filters: true,
				filters: JSON.stringify({ first_name: "{{ firstName }}" }),
				on_success: "function onSuccess(doc) { window.recordLoaded(doc.name) }",
			})
			cy.wrap(loadPage([resource], [variable("firstName", "String", '"Administrator"')])).then((pageScope: any) => {
				pageScope.setValueInVariable("firstName", "Guest")
				cy.wait(1200).then(() => expect(loaded).to.deep.equal(["Guest"]))
			})
		})

		it("drops a lookup that ends after the page closed", () => {
			cy.intercept(/\/api\/v2\/document\/User\?/, { body: { data: [{ name: "Administrator" }] }, delay: 300 }).as("lookup")
			const resource = documentResource({
				fetch_document_using_filters: true,
				filters: JSON.stringify({ first_name: "Administrator" }),
			})
			const pageScope: any = usePageScope()
			cy.then(() => {
				pageScope.setPageResources(page, [resource])
				pageScope.teardownPage()
			})
			waitForResponse("@lookup")
			cy.wait(200)
			cy.get("@getDoc.all").should("have.length", 0)
		})

		it("looks up the document name from other filters", () => {
			const resource = documentResource({
				fetch_document_using_filters: true,
				filters: JSON.stringify({ first_name: "Guest" }),
			})

			cy.wrap(loadPage([resource]))
			listQuery("@getList").should("deep.include", { fields: ["name"], filters: { first_name: "Guest" }, limit: "1" })
			requestURL("@getDoc").should("match", /\/User\/Guest$/)
		})

		it("transforms the document once, also when the transform edits it in place", () => {
			const transform = "function transform(doc) { doc.full_name = doc.full_name + '!' }"
			cy.wrap(loadPage([documentResource({ document_name: "Administrator", transform })])).then((pageScope: any) => {
				cy.wrap(pageScope.resources).its("user.doc.full_name").should("match", /[^!]!$/)
				cy.then(() => pageScope.resources.user.reload())
				cy.wrap(pageScope.resources).its("user.doc.full_name").should("match", /[^!]!$/)
			})
		})

		it("loads a document whose looked-up name is a number", () => {
			cy.intercept(/\/api\/v2\/document\/User\?/, { body: { data: [{ name: 5 }] } }).as("lookup")
			cy.intercept(/\/api\/v2\/document\/User\/5$/, { body: { data: { name: 5, full_name: "Five" } } })
			const resource = documentResource({
				fetch_document_using_filters: true,
				filters: JSON.stringify({ user_type: "System User" }),
			})
			cy.wrap(loadPage([resource])).then((pageScope: any) => {
				cy.wrap(pageScope.resources).its("user.doc.full_name").should("equal", "Five")
			})
		})

		it("reports a failed lookup", () => {
			cy.intercept(/\/api\/v2\/document\/User\?/, { statusCode: 403, body: { errors: [{ type: "PermissionError" }] } })
			expectLookupFailure()
		})

		it("leaves the resource empty when no document matches the filters", () => {
			const resource = documentResource({
				fetch_document_using_filters: true,
				filters: JSON.stringify({ first_name: "No Such User" }),
			})

			cy.wrap(loadPage([resource])).then((pageScope: any) => {
				waitForResponse("@getList")
				cy.wrap(pageScope.resources).should("have.property", "user", undefined)
			})
		})
	})

	describe("with data source version v1", () => {
		beforeEach(() => {
			useCodeStore().usesDataSourceV2 = false
			cy.intercept("/api/method/frappe.client.get_list*").as("getListV1")
			cy.intercept(/\/api\/method\/frappe\.client\.get(\?|$)/).as("getDocV1")
		})

		it("fetches a Document List as a list resource", () => {
			cy.wrap(loadPage([listResource()])).then((pageScope: any) => {
				requestBody("@getListV1").should("deep.include", {
					doctype: "User",
					fields: ["name", "full_name"],
					filters: { name: "Administrator" },
				})
				cy.wrap(pageScope.resources).its("users.data").should("deep.equal", [ADMINISTRATOR])
				cy.wrap(pageScope.resources).its("users.list.loading").should("equal", false)
				cy.get("@getList.all").should("have.length", 0)
			})
		})

		it("fetches an API Resource from the saved URL", () => {
			cy.intercept("/api/method/frappe.client.get_count*").as("getCountV1")
			const resource = {
				resource_name: "userCount",
				resource_type: "API Resource",
				url: "frappe.client.get_count",
				method: "POST",
				params: JSON.stringify({ doctype: "User", filters: { name: "Administrator" } }),
				auto: true,
			} as Resource

			cy.wrap(loadPage([resource])).then((pageScope: any) => {
				waitForResponse("@getCountV1")
				cy.wrap(pageScope.resources).its("userCount.data").should("equal", 1)
				cy.wrap(pageScope.resources).its("userCount.fetched").should("equal", true)
			})
		})

		it("looks up a document name with frappe.client", () => {
			cy.intercept("/api/method/frappe.client.get_value").as("getValue")
			const resource = documentResource({
				fetch_document_using_filters: true,
				filters: JSON.stringify({ first_name: "Administrator" }),
			})
			cy.wrap(loadPage([resource])).then((pageScope: any) => {
				waitForResponse("@getValue")
				cy.wrap(pageScope.resources).its("user.doc.name").should("equal", "Administrator")
				cy.get("@getList.all").should("have.length", 0)
			})
		})

		it("reports a failed lookup", () => {
			cy.intercept("/api/method/frappe.client.get_value", { statusCode: 403, body: { exc_type: "PermissionError" } })
			expectLookupFailure()
		})

		it("fetches a Document as a document resource", () => {
			cy.wrap(loadPage([documentResource({ document_name: "Administrator" })])).then((pageScope: any) => {
				waitForResponse("@getDocV1")
				cy.wrap(pageScope.resources).its("user.doc.user_type").should("equal", "System User")
				cy.wrap(pageScope.resources).its("user.save.submit").should("be.a", "function")
				cy.get("@getDoc.all").should("have.length", 0)
			})
		})
	})
})
