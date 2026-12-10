import Filters from "@/components/Filters.vue"
import type { DocTypeField } from "@/types"

const docfields = [
	{ fieldname: "from_date", fieldtype: "Date", label: "From Date", reqd: 0, read_only: 0 },
	{ fieldname: "to_date", fieldtype: "Date", label: "To Date", reqd: 0, read_only: 0 },
] as unknown as DocTypeField[]

const TODAY = '{{ new Date().toLocaleDateString("en-CA") }}'

describe("filters", () => {
	beforeEach(() => cy.viewport(1000, 600))

	it("filters a Date field by a {{ }} expression", () => {
		cy.mount(Filters as any, { props: { docfields, "onUpdate:modelValue": cy.spy().as("update") } })
		cy.contains("button", "Add filter").click()
		cy.get("[role='option']").contains("From Date").click()
		chooseOperator(0, "<=")
		cy.get("[aria-label='Use a {{ }} expression']").click()
		cy.get("#value .cm-content").type(TODAY, { parseSpecialCharSequences: false })
		cy.get("@update").should("have.been.calledWith", { from_date: ["<=", TODAY] })
	})

	it("loads saved filters and keeps the others when one changes", () => {
		const between = ["between", ["2026-12-01", "2026-12-31"]]
		const modelValue = { from_date: ["<=", TODAY], to_date: between }
		cy.mount(Filters as any, {
			props: { docfields, modelValue, "onUpdate:modelValue": cy.spy().as("update") },
		})
		cy.get("#value .cm-content").first().should("have.text", TODAY)
		chooseOperator(0, "Is")
		cy.get("@update").should("have.been.calledWith", { from_date: ["is", "set"], to_date: between })
	})

	// Fixes made earlier in this editor. Each test names the change it protects.

	it("keeps saved filters while the doctype's fields are not loaded (96b56a6212)", () => {
		const update = cy.spy().as("update")
		cy.mount(Filters as any, {
			props: { docfields: [], modelValue: { status: ["=", "Open"] }, "onUpdate:modelValue": update },
		}).then(({ wrapper }) => wrapper.setProps({ modelValue: { status: ["=", "Closed"] } }))
		cy.get("@update").should("not.have.been.calledWith", {})
	})

	it("does not crash when the doctype changes under saved filters", () => {
		const errors: unknown[] = []
		cy.mount(Filters as any, {
			props: { docfields, modelValue: { from_date: ["<=", TODAY] } },
			global: { config: { errorHandler: (error: unknown) => errors.push(error) } },
		}).then(({ wrapper }) => wrapper.setProps({ docfields: otherDocfields }))
		cy.wrap(errors).should("be.empty")
	})

	it("loads a filter saved without an operator (2a16c60523)", () => {
		cy.mount(Filters as any, { props: { docfields: otherDocfields, modelValue: { status: "Open" } } })
		cy.get("#operator").should("contain.text", "Equals")
		cy.get("#value").should("contain.text", "Open")
	})

	it("saves a Check filter as 1 or 0 (aef758ea0b)", () => {
		cy.mount(Filters as any, {
			props: {
				docfields: otherDocfields,
				modelValue: { enabled: 1 },
				"onUpdate:modelValue": cy.spy().as("update"),
			},
		})
		cy.get("#value").should("contain.text", "Yes")
		cy.get("#value button").click()
		cy.get("[role='option']").contains(/^No$/).click()
		cy.get("@update").should("have.been.calledWith", { enabled: ["=", 0] })
	})

	it("loads in-lists saved as a comma string or a flat list (fb06bc4a7c)", () => {
		cy.mount(Filters as any, {
			props: {
				docfields: otherDocfields,
				modelValue: { status: ["in", "Open, Closed"], subject: ["in", "a", "b"] },
				"onUpdate:modelValue": cy.spy().as("update"),
			},
		})
		cy.get("#value").eq(0).should("contain.text", "2 selected")
		cy.get("#value input").eq(0).should("have.value", "a, b")
		chooseOperator(1, "Not in")
		cy.get("@update").should("have.been.calledWithMatch", { status: ["in", ["Open", "Closed"]] })
	})

	it("offers Code and JSON fields, as before", () => {
		cy.mount(Filters as any, { props: { docfields: otherDocfields } })
		cy.contains("button", "Add filter").click()
		cy.get("[role='option']").should("contain.text", "Script").and("contain.text", "Payload")
	})
})

const otherDocfields = [
	{ fieldname: "status", fieldtype: "Select", label: "Status", options: "Open\nClosed" },
	{ fieldname: "subject", fieldtype: "Data", label: "Subject" },
	{ fieldname: "enabled", fieldtype: "Check", label: "Enabled" },
	{ fieldname: "script", fieldtype: "Code", label: "Script" },
	{ fieldname: "payload", fieldtype: "JSON", label: "Payload" },
] as unknown as DocTypeField[]

const chooseOperator = (row: number, label: string) => {
	cy.get("#operator button").eq(row).click()
	cy.get("[role='option']")
		.contains(new RegExp(`^${label}$`))
		.click()
}
