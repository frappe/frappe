// Vite plugin. frappe-ui keeps state such as its dialog stack on `globalThis`, so that two copies
// of one module in an app share it. An island has its own Vue. On a page of an app with frappe-ui
// it would take the app's stack, a ref its Vue cannot watch: a dialog is added and never drawn.
// Each island build keeps that state to itself.

const MODULE = "/frappe-ui/src/utils/moduleSingleton.ts";

export default function ownState() {
	return {
		name: "island-own-state",
		enforce: "pre",
		load(id) {
			if (id.split("?")[0].endsWith(MODULE))
				return "export const moduleSingleton = (key, create) => create();";
			return null;
		},
	};
}
