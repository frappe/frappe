import Filters from "@/components/Filters.vue"
import type { DocTypeField } from "@/types"

const docfields = [
	{ fieldname: "from_date", fieldtype: "Date", label: "From Date", reqd: 0, read_only: 0 },
] as DocTypeField[]

const TODAY = '{{ new Date().toLocaleDateString("en-CA") }}'

describe("filters", () => {
	beforeEach(() => cy.viewport(1000, 600))

	it("filters a Date field by a {{ }} expression", () => {
		cy.mount(Filters as any, { props: { docfields, "onUpdate:modelValue": cy.spy().as("update") } })
		cy.contains("button", "Add filter").click()
		cy.get("[role='option']").contains("From Date").click()
		chooseOperator("On or Before")
		cy.get("#value input").type(TODAY, { parseSpecialCharSequences: false })
		cy.get("@update").should("have.been.calledWith", { from_date: ["<=", TODAY] })
	})

	it("loads a between filter and switches it to is set", () => {
		const modelValue = { from_date: ["between", ["2026-12-01", TODAY]] }
		cy.mount(Filters as any, {
			props: { docfields, modelValue, "onUpdate:modelValue": cy.spy().as("update") },
		})
		cy.get("#value input").first().should("have.value", "2026-12-01")
		cy.get("#value input").last().should("have.value", TODAY)
		chooseOperator("Is")
		cy.get("@update").should("have.been.calledWith", { from_date: ["is", "set"] })
	})
})

const chooseOperator = (label: string) => {
	cy.get("#operator button").click()
	cy.get("[role='option']")
		.contains(new RegExp(`^${label}$`))
		.click()
}
