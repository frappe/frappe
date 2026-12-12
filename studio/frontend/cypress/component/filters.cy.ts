import Filters from "@/components/Filters.vue"
import type { DocTypeField } from "@/types"

const docfields = [
	{ fieldname: "from_date", fieldtype: "Date", label: "From Date" },
	{ fieldname: "to_date", fieldtype: "Date", label: "To Date" },
	{ fieldname: "status", fieldtype: "Select", label: "Status", options: "Open\nClosed" },
	{ fieldname: "subject", fieldtype: "Data", label: "Subject" },
	{ fieldname: "enabled", fieldtype: "Check", label: "Enabled" },
	{ fieldname: "notify", fieldtype: "Check", label: "Notify" },
	{ fieldname: "rate", fieldtype: "Float", label: "Rate" },
	{ fieldname: "response_time", fieldtype: "Duration", label: "Response Time" },
	{ fieldname: "script", fieldtype: "Code", label: "Script" },
	{ fieldname: "payload", fieldtype: "JSON", label: "Payload" },
] as unknown as DocTypeField[]

const TODAY = '{{ new Date().toLocaleDateString("en-CA") }}'

describe("filters", () => {
	beforeEach(() => cy.viewport(1000, 600))

	it("filters a Date field by a {{ }} expression", () => {
		mountFilters()
		cy.contains("button", "Add filter").click()
		cy.get("[role='option']").contains("From Date").click()
		chooseOperator(0, "<=")
		cy.get("[aria-label='Use a {{ }} expression']").click()
		cy.get("#value .cm-content").type(TODAY, { parseSpecialCharSequences: false })
		cy.get("@update").should("have.been.calledWith", { from_date: ["<=", TODAY] })
	})

	it("keeps saved filters as they were when one of them changes", () => {
		const between = ["between", ["2026-12-01", "2026-12-31"]]
		mountFilters({
			from_date: ["<=", TODAY],
			to_date: between,
			status: ["in", "Open, Closed"],
			payload: ["in", "a", "b"],
			subject: ["!=", ""],
			rate: 5,
			enabled: 1,
		})
		cy.get("#value .cm-content").should("have.text", TODAY)
		cy.get("[id=value]").eq(2).should("contain.text", "2 selected")
		cy.get("[id=value]").eq(6).find("button").click()
		cy.get("[role='option']").contains(/^No$/).click()
		cy.get("@update").should("have.been.calledWith", {
			from_date: ["<=", TODAY],
			to_date: between,
			status: ["in", ["Open", "Closed"]],
			payload: ["in", ["a", "b"]],
			subject: ["!=", ""],
			rate: ["=", 5],
			enabled: ["=", 0],
		})
	})

	it("keeps saved filters while the doctype's fields are not loaded", () => {
		mountFilters({ status: ["=", "Open"] }, { docfields: [] }).then(({ wrapper }) =>
			wrapper.setProps({ modelValue: { status: ["=", "Closed"] } }),
		)
		cy.get("@update").should("not.have.been.calledWith", {})
	})

	it("does not crash when the doctype changes under saved filters", () => {
		const errors: unknown[] = []
		cy.mount(Filters as any, {
			props: { docfields, modelValue: { from_date: ["<=", TODAY] } },
			global: { config: { errorHandler: (error: unknown) => errors.push(error) } },
		}).then(({ wrapper }) => wrapper.setProps({ docfields: docfields.slice(1) }))
		cy.wrap(errors).should("be.empty")
	})

	it("keeps a {{ }} expression when the field changes", () => {
		mountFilters({ enabled: "{{ true }}" })
		cy.get("#fieldname button").click()
		cy.focused().type("Notify")
		cy.get("[role='option']").contains("Notify").click()
		cy.get("@update").should("have.been.calledWith", { notify: ["=", "{{ true }}"] })
	})

	it("offers Like only on fields stored as text", () => {
		mountFilters({ subject: ["like", "%a%"], rate: 5 })
		cy.get("[id=operator]").eq(0).should("contain.text", "Like")
		cy.get("#operator button").eq(1).click()
		cy.get("[role='option']").should("contain.text", ">=").and("not.contain.text", "Like")
		cy.get("body").type("{esc}")
		cy.contains("button", "Add filter").click()
		cy.get("[role='option']")
			.should("contain.text", "Script")
			.and("contain.text", "Payload")
			.and("not.contain.text", "Response Time")
	})
})

const mountFilters = (modelValue = {}, props = {}) =>
	cy.mount(Filters as any, {
		props: { docfields, modelValue, "onUpdate:modelValue": cy.spy().as("update"), ...props },
	})

const chooseOperator = (row: number, label: string) => {
	cy.get("#operator button").eq(row).click()
	cy.get("[role='option']")
		.contains(new RegExp(`^${label}$`))
		.click()
}
