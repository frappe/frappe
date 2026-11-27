/**
 * The slots a Vue template declares. Plain JavaScript, because the build (vite/componentSlots.js)
 * and the editor both use it.
 *
 * @param {string} template
 * @returns {{ name: string, type: "named" | "default" }[]}
 */
export function parseSlotsFromTemplate(template) {
	const slots = new Map()

	// a comment can name a slot tag without drawing one
	const markup = template.replace(/<!--[\s\S]*?-->/g, "")

	for (const [, attributes] of markup.matchAll(/<slot\b([^>]*)>/gi)) {
		// `<slot :name="…">` is a dynamic forwarder (e.g. Link → Combobox), not a real
		// default slot — skip it rather than misreading the missing static name as "default"
		if (/:name\s*=/i.test(attributes)) continue
		const named = attributes.match(/(?:^|\s)name\s*=\s*["']([^"']*)["']/i)
		const name = named?.[1] || "default"
		if (!slots.has(name)) {
			slots.set(name, { name, type: named ? "named" : "default" })
		}
	}
	return [...slots.values()]
}
