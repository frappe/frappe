import { createApp } from "vue";
import { createPinia } from "pinia";
import { useLayoutBuilderStore } from "./store.js";
import LayoutBuilderComponent from "./components/LayoutBuilder.js";

class LayoutBuilder {
	constructor({ wrapper, frm }) {
		this.$wrapper = $(wrapper);
		this.frm = frm;
		this._app = null;
		this.store = null;
		this._setup();
	}

	_setup() {
		const pinia = createPinia();
		const app = createApp(LayoutBuilderComponent);
		app.use(pinia);
		this._app = app;
		this.store = useLayoutBuilderStore();
		this.store.init(this.frm);
		app.mount(this.$wrapper.get(0));
	}

	/** Call after frm.doc.fields changes (sync / after_save) */
	reload() {
		this.store?.reload();
	}

	destroy() {
		this._app?.unmount();
		this._app = null;
	}
}

frappe.provide("frappe.ui");
frappe.ui.LayoutBuilder = LayoutBuilder;
export default LayoutBuilder;
