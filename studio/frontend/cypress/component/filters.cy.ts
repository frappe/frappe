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
})

const chooseOperator = (row: number, label: string) => {
	cy.get("#operator button").eq(row).click()
	cy.get("[role='option']")
		.contains(new RegExp(`^${label}$`))
		.click()
}
