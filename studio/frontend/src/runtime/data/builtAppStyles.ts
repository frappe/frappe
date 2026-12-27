type Target = HTMLHeadElement | ShadowRoot
type Style = { path: string; css: string; hostCss?: string }

// An import runs once per bundle, so styles are kept for later mounts.
const styles: Style[] = []
const targets = new Set<Target>()

export function registerAppStyle(style: Style) {
	styles.push(style)
	for (const target of targets) addStyle(target, style)
}

export function mountAppStyles(target: Target) {
	targets.add(target)
	for (const style of styles) addStyle(target, style)
	return () => targets.delete(target)
}

function addStyle(target: Target, { path, css, hostCss = css }: Style) {
	const isShadowRoot = "adoptedStyleSheets" in target
	if (isShadowRoot) {
		// The island's main stylesheet is adopted, so it would win ties over a <style> element.
		const sheet = new CSSStyleSheet()
		sheet.replaceSync(hostCss)
		target.adoptedStyleSheets.push(sheet)
		// An adopted sheet skips @import, so only a file with imports also needs the element.
		if (!/@import/i.test(hostCss)) return
	}
	const element = target.ownerDocument.createElement("style")
	element.dataset.studioAppCss = path
	element.textContent = isShadowRoot ? hostCss : css
	target.append(element)
}
