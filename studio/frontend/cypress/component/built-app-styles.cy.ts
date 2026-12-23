import { mountAppStyles, registerAppStyle } from "@/runtime/data/builtAppStyles"

describe("app styles in an island", () => {
	it("win ties with the island's stylesheet and stay out of the host page", () => {
		const root = createIslandRoot()
		const hostHeading = document.body.appendChild(document.createElement("h1"))
		const hostFontSize = getComputedStyle(hostHeading).fontSize
		const fontSize = (selector: string) => getStyle(root, selector).fontSize

		registerAppStyle({ path: "early.css", css: "h1 { font-size: 41px }" })
		const stop = mountAppStyles(root)
		expect(fontSize("h1")).to.equal("41px")

		registerAppStyle({ path: "lazy.css", css: "p { font-size: 33px }" })
		expect(fontSize("p")).to.equal("33px")

		stop()
		registerAppStyle({ path: "late.css", css: "p { font-size: 50px }" })
		expect(fontSize("p")).to.equal("33px")
		expect(getComputedStyle(hostHeading).fontSize).to.equal(hostFontSize)
		expect(document.head.querySelector("style[data-studio-app-css]")).to.equal(null)
	})

	it("load imports, and the file's own rules still win ties", () => {
		const root = createIslandRoot()
		const stop = mountAppStyles(root)
		registerAppStyle({
			path: "imports.css",
			css: '@IMPORT url("data:text/css,h1{letter-spacing:3px}"); h1 { font-size: 42px }',
		})
		expect(getStyle(root, "h1").fontSize).to.equal("42px")
		cy.wrap(null).should(() => expect(getStyle(root, "h1").letterSpacing).to.equal("3px"))
		cy.then(stop)
	})
})

function createIslandRoot() {
	const host = document.body.appendChild(document.createElement("div"))
	const root = host.attachShadow({ mode: "open" })
	root.innerHTML = "<h1>Heading</h1><p>Text</p>"
	const islandSheet = new CSSStyleSheet()
	islandSheet.replaceSync("h1, p { font-size: 16px }")
	root.adoptedStyleSheets = [islandSheet]
	return root
}

function getStyle(root: ShadowRoot, selector: string) {
	return getComputedStyle(root.querySelector(selector)!)
}
