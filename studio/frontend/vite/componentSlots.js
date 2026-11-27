import fs from "fs"
import { parseSlotsFromTemplate } from "../src/utils/slotParser.js"

const QUERY = "?slots"
const PREFIX = "\0slots:"

/**
 * `import slots from "./Button.vue?slots"` gives the slots Button.vue declares. The editor needs
 * only these from the component libraries, so their sources stay out of its bundle.
 */
export default function componentSlots() {
	return {
		name: "studio-component-slots",
		enforce: "pre",

		async resolveId(source, importer) {
			if (!source.endsWith(QUERY)) return null
			const resolved = await this.resolve(source.slice(0, -QUERY.length), importer, { skipSelf: true })
			return resolved && PREFIX + resolved.id
		},

		load(id) {
			if (!id.startsWith(PREFIX)) return null
			const file = id.slice(PREFIX.length)
			this.addWatchFile(file)
			return `export default ${JSON.stringify(parseSlotsFromTemplate(fs.readFileSync(file, "utf-8")))}`
		},
	}
}
