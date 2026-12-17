import { registerGlobalComponents as registerControls } from "./components/controls/index.js";
import AttachmentGalleryControl from "./components/controls/AttachmentGalleryControl.vue";
import FetchFromControl from "./components/controls/FetchFromControl.vue";

export function registerGlobalComponents(app) {
	registerControls(app);
	app.component("AttachmentGalleryControl", AttachmentGalleryControl).component(
		"FetchFromControl",
		FetchFromControl
	);
}
