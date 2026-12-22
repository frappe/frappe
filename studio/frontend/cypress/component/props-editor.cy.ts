import { pinia } from "../support/component"

import { setActivePinia } from "pinia"
import { reactive } from "vue"
// @ts-ignore
import {
	createDocumentResource,
	createListResource,
	createResource,
	resourcesPlugin,
	TextInput,
} from "frappe-ui"
import { NumberCard } from "frappe-ui/charts"

import PropsEditor from "@/components/PropsEditor.vue"
import Block from "@/runtime/utils/block"
import { COMPONENTS } from "@/data/components"
import { getBlockInstance } from "@/runtime/utils/serializer"
import { registerGlobalComponents } from "@/runtime/globals"
import { getComponentProps } from "@/utils/components"
import { usePageScope } from "@/runtime/stores/codeStore"

const propRow = (propName: string) => cy.contains(".group", new RegExp(`^\\s*${propName}\\s*$`))

describe("props editor", () => {
	let block: Block

	beforeEach(() => {
		Block.setComponents(COMPONENTS)
		setActivePinia(pinia)
		Object.assign(window, { __APP_COMPONENTS__: { NumberCard } })
		block = getBlockInstance({
			componentName: "NumberCard",
			componentProps: { title: "Total Sales", value: 123456, delta: 10, deltaCaption: "vs last month" },
		})
		cy.mount(PropsEditor as any, {
			props: { block },
			global: { plugins: [pinia, resourcesPlugin, { install: registerGlobalComponents }] },
		})
		propRow("delta").find("input").should("have.value", "10")
	})

	it("removes a prop when its value is cleared, so the component default applies", () => {
		propRow("delta").find("button").last().click()
		cy.wrap(block).its("componentProps").should("not.have.property", "delta")
		propRow("delta").find("input").should("have.value", "")

		propRow("title").find("input").clear().blur()
		cy.wrap(block).its("componentProps").should("not.have.property", "title")
	})

	it("keeps an empty value on a required prop", () => {
		propRow("value").find("button").last().click()
		cy.wrap(block).its("componentProps.value").should("equal", "")
	})

	it("saves a number prop as a number, also when it accepts null", () => {
		propRow("delta").find("input").should("have.attr", "type", "number").clear().type("0").blur()
		cy.wrap(block).its("componentProps.delta").should("equal", 0)
	})

	it("syncs a prop with a field of an object that the page script returns", () => {
		const scope = usePageScope() as any
		scope.pageScriptBindings = { form: reactive({ leave_type: "Casual Leave" }) }
		const syncWith = (propName: string, pick: () => void) => {
			propRow(propName).find("button").first().click()
			cy.get('[data-slot="footer"] [role="switch"]').click()
			pick()
			cy.wrap(block).its(`componentProps.${propName}`).should("have.property", "$type", "variable")
		}

		syncWith("title", () => cy.contains('[role="option"]', "form.leave_type").click())
		cy.wrap(block).its("componentProps.title.name").should("equal", "form.leave_type")

		syncWith("error", () => {
			cy.get('[data-slot="search"] input').type("form.reason")
			cy.contains('Use "form.reason"').should("be.visible")
			cy.get('[data-slot="search"] input').type(" + 1")
			cy.contains('Use "form.reason + 1"').should("not.exist")
			cy.get('[data-slot="search"] input').clear().type("form.reason{enter}")
		})
		cy.wrap(block).its("componentProps.error.name").should("equal", "form.reason")
		cy.then(() => (scope.pageScriptBindings = {}))
	})
})

describe("prop input types", () => {
	it("reads a nullable number type from the JSON types when the build keeps no runtime type", () => {
		// a production build compiles `delta?: number | null` to `delta: {}`
		const props = getComponentProps("NumberCard", { props: { delta: {}, title: {} } } as any)
		expect(props.delta.inputType).to.equal("number")
		expect(props.title.inputType).to.equal("text")
	})
})

describe("dynamic value selector", () => {
	it("lists the fields of a data source and quotes a key that is not an identifier", () => {
		Block.setComponents(COMPONENTS)
		setActivePinia(pinia)
		Object.assign(window, { __APP_COMPONENTS__: { NumberCard } })
		const scope = usePageScope() as any
		scope.resources = {
			employee: {
				data: { first_name: "Sam", middle_name: null, skills: [], "date of joining": "2020-01-01" },
			},
		}
		const block = getBlockInstance({ componentName: "NumberCard", componentProps: { title: "" } })
		cy.mount(PropsEditor as any, {
			props: { block },
			global: { plugins: [pinia, resourcesPlugin, { install: registerGlobalComponents }] },
		})

		propRow("title").find("button").first().click()
		cy.contains('[role="option"]', "employee.data.first_name").should("contain", "string")
		cy.contains('[role="option"]', "employee.data.middle_name").should("not.contain", "object")
		cy.contains('[role="option"]', "employee.data.skills").should("contain", "array")
		cy.contains('[role="option"]', 'employee.data["date of joining"]').click()
		cy.wrap(block).its("componentProps.title").should("equal", '{{ employee.data["date of joining"] }}')
		cy.then(() => (scope.resources = {}))
	})

	it("turns on sync by default for a v-model prop only", () => {
		Block.setComponents(COMPONENTS)
		setActivePinia(pinia)
		Object.assign(window, { __APP_COMPONENTS__: { TextInput } })
		const scope = usePageScope() as any
		scope.pageScriptBindings = { form: reactive({ leave_type: "" }) }
		const block = getBlockInstance({ componentName: "TextInput", componentProps: { label: "" } })
		cy.mount(PropsEditor as any, {
			props: { block },
			global: { plugins: [pinia, resourcesPlugin, { install: registerGlobalComponents }] },
		})
		const syncSwitch = () => cy.get('[data-slot="footer"] [role="switch"]')

		propRow("label").find("button").first().click()
		syncSwitch().should("have.attr", "aria-checked", "false")
		cy.get("body").type("{esc}")

		propRow("modelValue").find("button").first().click()
		syncSwitch().should("have.attr", "aria-checked", "true")
		cy.contains('[role="option"]', "form.leave_type").click()
		cy.wrap(block)
			.its("componentProps.modelValue")
			.should("deep.equal", { $type: "variable", name: "form.leave_type" })
		cy.then(() => (scope.pageScriptBindings = {}))
	})

	it("keeps sync off for a v-model prop only while it has a one-way value", () => {
		Block.setComponents(COMPONENTS)
		setActivePinia(pinia)
		Object.assign(window, { __APP_COMPONENTS__: { TextInput } })
		const scope = usePageScope() as any
		scope.pageScriptBindings = { form: reactive({ leave_type: "", reason: "" }) }
		const block = getBlockInstance({
			componentName: "TextInput",
			componentProps: { modelValue: "{{ form.leave_type }}" },
		})
		cy.mount(PropsEditor as any, {
			props: { block },
			global: { plugins: [pinia, resourcesPlugin, { install: registerGlobalComponents }] },
		})

		// a code value has its own `.group` inside the row, so take the outer row by its label
		const openModelValue = () =>
			cy
				.get(".group.w-full")
				.filter((_, row) => row.innerText.trim().startsWith("modelValue"))
				.first()
				.find("button")
				.first()
				.click()
		const syncSwitch = () => cy.get('[data-slot="footer"] [role="switch"]')

		openModelValue()
		syncSwitch().should("have.attr", "aria-checked", "false")
		cy.contains('[role="option"]', "form.reason").click()
		cy.wrap(block).its("componentProps.modelValue").should("equal", "{{ form.reason }}")

		// clearing the value, as the editor does, turns the default back on
		cy.then(() => block.removeProp("modelValue"))
		openModelValue()
		syncSwitch().should("have.attr", "aria-checked", "true")
		cy.contains('[role="option"]', "form.leave_type").click()
		cy.wrap(block)
			.its("componentProps.modelValue")
			.should("deep.equal", { $type: "variable", name: "form.leave_type" })
		cy.then(() => (scope.pageScriptBindings = {}))
	})

	it("shows the sync switch when the page has nothing to pick", () => {
		Block.setComponents(COMPONENTS)
		setActivePinia(pinia)
		Object.assign(window, { __APP_COMPONENTS__: { TextInput } })
		const block = getBlockInstance({ componentName: "TextInput", componentProps: {} })
		cy.mount(PropsEditor as any, {
			props: { block },
			global: { plugins: [pinia, resourcesPlugin, { install: registerGlobalComponents }] },
		})

		propRow("modelValue").find("button").first().click()
		cy.get('[data-slot="footer"] [role="switch"]').should("have.attr", "aria-checked", "true").click()
		cy.get('[data-slot="search"] input').type("1 + 1{enter}")
		cy.wrap(block).its("componentProps.modelValue").should("equal", "{{ 1 + 1 }}")
	})

	it("lists the data and loading state of a resource and no functions from a page script object", () => {
		Block.setComponents(COMPONENTS)
		setActivePinia(pinia)
		Object.assign(window, { __APP_COMPONENTS__: { NumberCard } })
		const scope = usePageScope() as any
		scope.pageScriptBindings = {
			employee: createResource({ url: "get_employee", auto: false, initialData: { name: "HR-EMP-0001" } }),
			tasks: createListResource({ doctype: "ToDo", auto: false }),
			request: createDocumentResource({ doctype: "Leave Application", name: "LA-0001", auto: false }),
			form: reactive({ leave_type: "", submit: () => {} }),
		}
		const block = getBlockInstance({ componentName: "NumberCard", componentProps: { title: "" } })
		cy.mount(PropsEditor as any, {
			props: { block },
			global: { plugins: [pinia, resourcesPlugin, { install: registerGlobalComponents }] },
		})

		propRow("title").find("button").first().click()
		cy.get('[role="option"]')
			.then((options) => [...options].map((option) => option.innerText.split("\n")[0].trim()))
			.should("deep.equal", [
				"employee",
				"employee.data",
				"employee.data.name",
				"employee.loading",
				"employee.error",
				"tasks",
				"tasks.data",
				"tasks.list.loading",
				"tasks.list.error",
				"request",
				"request.doc",
				"request.get.loading",
				"request.get.error",
				"form",
				"form.leave_type",
			])
		cy.then(() => (scope.pageScriptBindings = {}))
	})
})
