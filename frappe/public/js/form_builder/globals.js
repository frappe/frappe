import { registerGlobalComponents as registerControls } from "./components/controls/index.js";
import AttachmentGalleryControl from "./components/controls/AttachmentGalleryControl.js";
import FetchFromControl from "./components/controls/FetchFromControl.js";

export function registerGlobalComponents(app) {
	registerControls(app);
	app.component("AttachmentGalleryControl", AttachmentGalleryControl).component(
		"FetchFromControl",
		FetchFromControl
	);
}
