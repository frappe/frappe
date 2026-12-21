import { pinia } from "../support/component"

import { setActivePinia } from "pinia"
import { defineComponent, h } from "vue"
import { createRouter, createMemoryHistory } from "vue-router"
// @ts-ignore
import { resourcesPlugin } from "frappe-ui"

import AppComponent from "@/runtime/components/AppComponent.vue"
import StudioCanvas from "@/components/StudioCanvas.vue"
import useCanvasStore from "@/stores/canvasStore"
import { registerGlobalComponents } from "@/runtime/globals"

import Block from "@/runtime/utils/block"
import { COMPONENTS } from "@/data/components"
import { getBlockInstance, getBlockString } from "@/runtime/utils/serializer"
import getBlockTemplate from "@/utils/blockTemplate"
import { canPasteStylesTo, copyBlockStyles, pasteBlockStyles } from "@/utils/styleCopyPaste"
import type { BlockOptions } from "@/types"

function container(componentId: string, styles: Partial<BlockOptions> = {}) {
	return getBlockInstance({ componentId, componentName: "container", originalElement: "div", ...styles })
}

const root = () => getBlockInstance({ ...getBlockTemplate("body") })

describe("copy and paste block styles", () => {
	beforeEach(() => {
		Block.setComponents(COMPONENTS)
		setActivePinia(pinia)
	})

	it("merges every breakpoint's styles into another block, not back into the source", () => {
		const source = container("source", {
			baseStyles: { color: "red", padding: "8px" },
			tabletStyles: { padding: "4px" },
			mobileStyles: { display: "none" },
		})
		const target = container("target", { baseStyles: { color: "blue", margin: "2px" } })

		copyBlockStyles(source)
		expect(canPasteStylesTo(source)).to.be.false
		pasteBlockStyles(target)

		expect(target.baseStyles).to.deep.equal({ color: "red", margin: "2px", padding: "8px" })
		expect(target.tabletStyles).to.deep.equal({ padding: "4px" })
		expect(target.mobileStyles).to.deep.equal({ display: "none" })
	})

	it("pastes one page's root styles onto another page's root", () => {
		const sourceRoot = root()
		sourceRoot.setStyle("background", "black")
		const targetRoot = root()

		copyBlockStyles(sourceRoot)
		pasteBlockStyles(targetRoot)

		expect(targetRoot.baseStyles.background).to.equal("black")
	})
})

describe("slot content", () => {
	beforeEach(() => {
		Block.setComponents(COMPONENTS)
		setActivePinia(pinia)
	})

	// Studio's own writers store { slotName, slotContent }. JSON written by hand often skips
	// the wrapper, and dropping it would lose the whole slot without an error.
	it("keeps slot content written as a bare array", () => {
		const block = getBlockInstance({
			componentId: "repeater-1",
			componentName: "Repeater",
			componentSlots: {
				default: [{ componentId: "row-1", componentName: "container", originalElement: "div" }],
			} as any,
		})

		const slot = block.componentSlots.default
		expect(slot.slotName).to.equal("default")
		expect(slot.slotId).to.equal("repeater-1:default")
		expect(slot.parentBlockId).to.equal("repeater-1")
		expect(slot.slotContent).to.have.length(1)
		expect(slot.slotContent[0]).to.be.instanceOf(Block)
		expect(slot.slotContent[0].componentId).to.equal("row-1")
	})

	it("keeps what a component shows without a default slot when only a named slot is set", () => {
		const block = getBlockInstance({
			componentId: "button-1",
			componentName: "Button",
			componentProps: { label: "Add" },
			componentSlots: {
				prefix: {
					slotName: "prefix",
					slotContent: [{ componentId: "icon-1", componentName: "container", originalElement: "span" }],
				},
			},
		})
		cy.mount(
			defineComponent({ setup: () => () => h(AppComponent, { block }) }),
			{ global: { plugins: [pinia, { install: registerGlobalComponents }] } },
		)
		cy.get('[data-component-id="button-1"]').should("contain.text", "Add")
		cy.get('[data-component-id="icon-1"]').should("exist")
	})

	it("keeps a component's own content beside the placeholder of an empty slot in the editor", () => {
		const button = {
			componentId: "button-1",
			componentName: "Button",
			componentProps: { label: "Add" },
			componentSlots: { prefix: { slotName: "prefix", slotContent: [] } },
		}
		const router = createRouter({
			history: createMemoryHistory(),
			routes: [{ path: "/", component: { template: "<div />" } }],
		})
		cy.mount(StudioCanvas as any, {
			props: { componentTree: getBlockInstance({ ...getBlockTemplate("body"), children: [button] }) },
			global: { plugins: [pinia, router, resourcesPlugin, { install: registerGlobalComponents }] },
		}).then(({ wrapper }) => {
			useCanvasStore().activeCanvas = wrapper.vm as any
		})

		const buttonSelector = '.__studio_component__[data-component-id="button-1"][data-breakpoint="desktop"]'
		cy.get(buttonSelector).should("contain.text", "Add")
		cy.get(`${buttonSelector} .__studio_component_slot__`).then(($placeholder) => {
			const label = $placeholder[0].nextElementSibling as HTMLElement
			expect($placeholder[0].offsetWidth).to.be.at.least(20)
			expect(label.scrollWidth).to.equal(label.clientWidth)
		})
	})

	// The undo history and autosave copy the page. If the copy uses the same slot object as the
	// page, the copy can replace the blocks in that slot with plain objects. These objects have
	// no methods and no parent block.
	it("keeps the blocks inside a slot unchanged when the page is copied", () => {
		const block = getBlockInstance({
			componentId: "repeater-1",
			componentName: "Repeater",
			componentSlots: {
				default: {
					slotName: "default",
					slotContent: [{ componentId: "row-1", componentName: "container", originalElement: "div" }],
				},
			} as any,
		})

		const copy = JSON.parse(getBlockString(block))

		const child = block.componentSlots.default.slotContent[0]
		expect(child).to.be.instanceOf(Block)
		expect(child.parentBlock).to.equal(block)
		expect(copy.componentSlots.default.slotContent[0].componentId).to.equal("row-1")
	})
})

describe("visibility condition", () => {
	it("keeps a condition that is turned off when the page is copied", () => {
		const block = container("hidden-row", { visibilityCondition: "{{ showRow }}" })
		block.toggleVisibilityCondition()

		const copy = getBlockInstance(getBlockString(block))

		expect(copy.visibilityCondition).to.be.undefined
		expect(copy.hasVisibilityCondition()).to.equal("{{ showRow }}")
		copy.toggleVisibilityCondition()
		expect(copy.visibilityCondition).to.equal("{{ showRow }}")
	})
})
