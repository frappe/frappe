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

// loads in the command queue, so the stubs and spies set up before it see its requests
function openPage(resources: Resource[], variables: Variable[] = []) {
	return cy.then(() => loadPage(resources, variables))
}

// a Document data source that finds its document by filters
function documentByFilters(filters: Record<string, any>, overrides: Record<string, any> = {}): Resource {
	return documentResource({ fetch_document_using_filters: true, filters: JSON.stringify(filters), ...overrides })
}

function apiResource(overrides: Record<string, any>): Resource {
	return {
		resource_name: "userCount",
		resource_type: "API Resource",
		url: "frappe.client.get_count",
		method: "GET",
		auto: true,
		...overrides,
	} as Resource
}

const LOOKUP = /\/api\/v2\/document\/User\?/
const documentURL = (name: string | number) => new RegExp(`/api/v2/document/User/${name}$`)

// the names that success scripts were called with, in order
const RECORD_SUCCESS = "function onSuccess(data) { window.recordLoaded(data.name) }"
function recordSuccess() {
	const loaded: string[] = []
	cy.window().then((win: any) => (win.recordLoaded = (name: string) => loaded.push(name)))
	return loaded
}

// setPageResources is not awaited, so the page closes while the stubbed "@pending" request is open
function closeWhileLoading(resources?: Resource[]) {
	cy.then(() => {
		usePageScope().setPageResources(page, resources)
		usePageScope().teardownPage()
	})
	cy.wait("@pending")
	cy.wait(200)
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
		useCodeStore().dataSourceVersion = "v2"
	})

	afterEach(() => usePageScope().teardownPage())

	describe("Document List", () => {
		it("fetches the saved fields, filters, sort and limit", () => {
			openPage([listResource({ sort_field: "creation", sort_order: "DESC" })])

			listQuery("@getList").should((query) => {
				expect(query.fields).to.deep.equal(["name", "full_name"])
				expect(query.filters).to.deep.equal({ name: "Administrator" })
				expect(query.order_by).to.equal("creation DESC")
				expect(query.limit).to.equal("5")
			})
		})

		it("fetches all fields when none are saved", () => {
			openPage([listResource({ fields: "[]" })]).then((pageScope: any) => {
				listQuery("@getList").its("fields").should("deep.equal", ["*"])
				cy.wrap(pageScope.resources)
					.its("users.data.0")
					.should("include.keys", ["name", "email", "user_type"])
			})
		})

		it("does not fetch until asked when auto fetch is off", () => {
			openPage([listResource({ auto: false })]).then((pageScope: any) => {
				cy.get("@getList.all").should("have.length", 0)
				cy.then(() => pageScope.resources.users.reload())
				waitForResponse("@getList")
				cy.wrap(pageScope.resources).its("users.data").should("deep.equal", [ADMINISTRATOR])
			})
		})

		it("runs the transform on fetched rows", () => {
			const transform = "function transform(data) { return data.map((user) => user.full_name.toUpperCase()) }"
			openPage([listResource({ transform })]).then((pageScope: any) => {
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

			openPage([listResource({ filters })], variables).then((pageScope: any) => {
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
			openPage([listResource({ filters })], [variable("userType", "Object", "null")])
			listQuery("@getList").its("filters").should("deep.equal", { name: "Administrator" })
		})
	})

	describe("API Resource", () => {
		it("calls the method with evaluated params", () => {
			cy.intercept("/api/v2/method/frappe.client.get_count*").as("getCount")
			const resource = apiResource({
				url: "/api/method/frappe.client.get_count",
				method: "POST",
				// only top-level params are evaluated
				params: JSON.stringify({ doctype: "{{ doctypeName }}", filters: { name: "Administrator" } }),
			})

			openPage([resource], [variable("doctypeName", "String", '"User"')]).then((pageScope: any) => {
				requestBody("@getCount").should("deep.equal", {
					doctype: "User",
					filters: { name: "Administrator" },
				})
				cy.wrap(pageScope.resources).its("userCount.data").should("equal", 1)
			})
		})

		it("loads for a changed binding after a script submitted other params", () => {
			cy.intercept("/api/v2/method/frappe.client.get_count*").as("getCount")
			const resource = apiResource({ params: JSON.stringify({ doctype: "{{ doctypeName }}" }) })

			openPage([resource], [variable("doctypeName", "String", '"User"')]).then((pageScope: any) => {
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
			const resource = apiResource({ resource_name: "ping", url })

			openPage([resource]).then((pageScope: any) => {
				requestURL("@ping").should("include", url)
				cy.wrap(pageScope.resources).its("ping.data").should("equal", "pong")
			})
		})
	})

	describe("after the page closed", () => {
		const RECORD_TRANSFORM = "function transform(data) { window.recordTransform(); return data }"
		function stubTransform() {
			const recordTransform = cy.stub()
			cy.window().then((win: any) => (win.recordTransform = recordTransform))
			return recordTransform
		}

		it("does not run the scripts of a pending list or API request", () => {
			const loaded = recordSuccess()
			const recordTransform = stubTransform()
			cy.intercept(LOOKUP, { body: { data: [ADMINISTRATOR] }, delay: 300 }).as("slowList")
			cy.intercept(/\/api\/v2\/method\/frappe\.ping/, { body: { data: { name: "pong" } }, delay: 300 }).as("slowPing")
			const resources = [
				listResource({ on_success: RECORD_SUCCESS, transform: RECORD_TRANSFORM }),
				apiResource({ url: "frappe.ping", on_success: RECORD_SUCCESS, transform: RECORD_TRANSFORM }),
			]
			openPage(resources).then((pageScope: any) => {
				pageScope.teardownPage()
				recordTransform.resetHistory()
			})
			cy.wait(["@slowList", "@slowPing"])
			cy.wait(100).then(() => {
				expect(loaded).to.deep.equal([])
				expect(recordTransform).not.to.have.been.called
			})
		})

		it("does not run the transform of a list when another page loads a newer copy of its document", () => {
			const recordTransform = stubTransform()
			cy.intercept(LOOKUP, { body: { data: [ADMINISTRATOR] } })
			cy.intercept(documentURL("Administrator"), { body: { data: { ...ADMINISTRATOR, full_name: "Renamed" } } })
			openPage([listResource({ transform: RECORD_TRANSFORM })]).then((pageScope: any) => {
				cy.wrap(pageScope.resources).its("users.data.0.full_name").should("equal", ADMINISTRATOR.full_name)
				cy.then(() => {
					pageScope.teardownPage()
					recordTransform.resetHistory()
				})
			})
			openPage([documentResource({ document_name: "Administrator" })]).then((pageScope: any) => {
				cy.wrap(pageScope.resources).its("user.doc.full_name").should("equal", "Renamed")
				cy.then(() => expect(recordTransform).not.to.have.been.called)
			})
		})

		it("does not add the data sources that were loading", () => {
			cy.intercept("POST", "/api/method/frappe.client.get_list", { body: { message: [listResource()] }, delay: 300 }).as("pending")
			closeWhileLoading()
			cy.get("@getList.all").should("have.length", 0)
		})

		it("does not load a document whose lookup was pending", () => {
			cy.intercept(LOOKUP, { body: { data: [{ name: "Administrator" }] }, delay: 300 }).as("pending")
			closeWhileLoading([documentByFilters({ first_name: "Administrator" })])
			cy.get("@getDoc.all").should("have.length", 0)
		})
	})

	const failedLookups = [
		["v2", LOOKUP, { errors: [{ type: "PermissionError" }] }],
		["v1", "/api/method/frappe.client.get_value", { exc_type: "PermissionError" }],
	] as const
	for (const [version, url, body] of failedLookups) {
		it(`reports a failed document lookup on ${version}`, () => {
			useCodeStore().dataSourceVersion = version
			cy.intercept(url, { statusCode: 403, body })
			cy.then(() =>
				loadPage([documentByFilters({ first_name: "Administrator" })]).then(
					() => "loaded",
					() => "rejected",
				),
			).should("equal", "rejected")
		})
	}

	const emptyFilters = [
		["the name", { name: "{{ userId }}" }],
		["one of the filters", { name: ["=", "{{ userId }}"], user_type: "System User" }],
	] as const
	for (const version of ["v1", "v2"] as const) {
		for (const [source, filters] of emptyFilters) {
			it(`loads no document on ${version} until ${source} has a value`, () => {
				useCodeStore().dataSourceVersion = version
				cy.intercept(documentURL("Administrator"), { body: { data: ADMINISTRATOR } })
				cy.intercept(/\/api\/method\/frappe\.client\.get(\?|$)/, { body: { message: ADMINISTRATOR } })
				const resource = documentByFilters(filters)
				openPage([resource], [variable("userId", "Object", "null")]).then((pageScope: any) => {
					expect(pageScope.resources.user).to.equal(undefined)
					cy.then(() => pageScope.setValueInVariable("userId", "Administrator"))
					cy.wrap(pageScope.resources).its("user.doc.name").should("equal", "Administrator")
				})
			})
		}
	}

	describe("Document", () => {
		it("fetches the saved document", () => {
			openPage([documentResource({ document_name: "Administrator" })]).then((pageScope: any) => {
				requestURL("@getDoc").should("match", /\/User\/Administrator$/)
				cy.wrap(pageScope.resources).its("user.doc.user_type").should("equal", "System User")
			})
		})

		it("uses a name filter as the document name without a lookup", () => {
			const resource = documentByFilters({ name: "{{ userId }}" })
			openPage([resource], [variable("userId", "String", '"Guest"')]).then((pageScope: any) => {
				requestURL("@getDoc").should("match", /\/User\/Guest$/)
				cy.wrap(pageScope.resources).its("user.doc.user_type").should("equal", "Website User")
				cy.get("@getList.all").should("have.length", 0)
			})
		})

		const numberNames = [
			["a name filter", { name: ["=", "{{ userId }}"] }],
			["a lookup", { user_type: "System User" }],
		] as const
		for (const [source, filters] of numberNames) {
			it(`accepts a number as the document name from ${source}`, () => {
				cy.intercept(LOOKUP, { body: { data: [{ name: 5 }] } })
				cy.intercept(documentURL(5), { body: { data: { name: 5, full_name: "Five" } } })
				openPage([documentByFilters(filters)], [variable("userId", "Number", 5)]).then((pageScope: any) => {
					cy.wrap(pageScope.resources).its("user.doc.full_name").should("equal", "Five")
				})
			})
		}

		it("does not run the success script of a document while its replacement is looked up", () => {
			const loaded = recordSuccess()
			cy.intercept(LOOKUP, (request) => {
				const slow = request.url.includes("Guest")
				request.reply({ body: { data: [{ name: slow ? "Guest" : "Administrator" }] }, delay: slow ? 600 : 0 })
			})
			cy.intercept(documentURL("Administrator"), { body: { data: { name: "Administrator" } }, delay: 300 })
			const resource = documentByFilters({ first_name: "{{ firstName }}" }, { on_success: RECORD_SUCCESS })
			openPage([resource], [variable("firstName", "String", '"Administrator"')]).then((pageScope: any) => {
				pageScope.setValueInVariable("firstName", "Guest")
				cy.wait(1200).then(() => expect(loaded).to.deep.equal(["Guest"]))
			})
		})

		it("looks up the document name from other filters", () => {
			openPage([documentByFilters({ first_name: "Guest" })])
			listQuery("@getList").should("deep.include", { fields: ["name"], filters: { first_name: "Guest" }, limit: "1" })
			requestURL("@getDoc").should("match", /\/User\/Guest$/)
		})

		it("transforms the document once, also when the transform edits it in place", () => {
			const transform = "function transform(doc) { doc.full_name = doc.full_name + '!' }"
			openPage([documentResource({ document_name: "Administrator", transform })]).then((pageScope: any) => {
				cy.wrap(pageScope.resources).its("user.doc.full_name").should("match", /[^!]!$/)
				cy.then(() => pageScope.resources.user.reload())
				cy.wrap(pageScope.resources).its("user.doc.full_name").should("match", /[^!]!$/)
			})
		})

		it("leaves the resource empty when no document matches the filters", () => {
			openPage([documentByFilters({ first_name: "No Such User" })]).then((pageScope: any) => {
				waitForResponse("@getList")
				cy.wrap(pageScope.resources).should("have.property", "user", undefined)
			})
		})
	})

	describe("with data source version v1", () => {
		beforeEach(() => {
			useCodeStore().dataSourceVersion = "v1"
			cy.intercept("/api/method/frappe.client.get_list*").as("getListV1")
			cy.intercept(/\/api\/method\/frappe\.client\.get(\?|$)/).as("getDocV1")
		})

		it("fetches a Document List as a list resource", () => {
			openPage([listResource()]).then((pageScope: any) => {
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
			const resource = apiResource({
				method: "POST",
				params: JSON.stringify({ doctype: "User", filters: { name: "Administrator" } }),
			})

			openPage([resource]).then((pageScope: any) => {
				waitForResponse("@getCountV1")
				cy.wrap(pageScope.resources).its("userCount.data").should("equal", 1)
				cy.wrap(pageScope.resources).its("userCount.fetched").should("equal", true)
			})
		})

		it("looks up a document name with frappe.client", () => {
			cy.intercept("/api/method/frappe.client.get_value").as("getValue")
			openPage([documentByFilters({ first_name: "Administrator" })]).then((pageScope: any) => {
				waitForResponse("@getValue")
				cy.wrap(pageScope.resources).its("user.doc.name").should("equal", "Administrator")
				cy.get("@getList.all").should("have.length", 0)
			})
		})

		it("fetches a Document as a document resource", () => {
			openPage([documentResource({ document_name: "Administrator" })]).then((pageScope: any) => {
				waitForResponse("@getDocV1")
				cy.wrap(pageScope.resources).its("user.doc.user_type").should("equal", "System User")
				cy.wrap(pageScope.resources).its("user.save.submit").should("be.a", "function")
				cy.get("@getDoc.all").should("have.length", 0)
			})
		})
	})
})
