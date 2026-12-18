import AttachControl from "./AttachControl.js";
import ButtonControl from "./ButtonControl.js";
import CheckControl from "./CheckControl.js";
import CodeControl from "./CodeControl.js";
import DataControl from "./DataControl.js";
import GeolocationControl from "./GeolocationControl.js";
import ImageControl from "./ImageControl.js";
import LinkControl from "./LinkControl.js";
import RatingControl from "./RatingControl.js";
import SelectControl from "./SelectControl.js";
import SignatureControl from "./SignatureControl.js";
import TableControl from "./TableControl.js";
import TextControl from "./TextControl.js";
import TextEditorControl from "./TextEditorControl.js";

export function registerGlobalComponents(app) {
	frappe.require("/assets/frappe/js/form_builder/components/controls/controls.css");
	app.component("AttachControl", AttachControl)
		.component("AttachImageControl", AttachControl)
		.component("AutocompleteControl", DataControl)
		.component("BarcodeControl", DataControl)
		.component("ButtonControl", ButtonControl)
		.component("CheckControl", CheckControl)
		.component("CodeControl", CodeControl)
		.component("ColorControl", DataControl)
		.component("CurrencyControl", DataControl)
		.component("DataControl", DataControl)
		.component("DateControl", DataControl)
		.component("DatetimeControl", DataControl)
		.component("DurationControl", DataControl)
		.component("DynamicLinkControl", DataControl)
		.component("FloatControl", DataControl)
		.component("GeolocationControl", GeolocationControl)
		.component("HeadingControl", ButtonControl)
		.component("HTMLControl", DataControl)
		.component("HTMLEditorControl", CodeControl)
		.component("IconControl", DataControl)
		.component("ImageControl", ImageControl)
		.component("IntControl", DataControl)
		.component("JSONControl", CodeControl)
		.component("LinkControl", LinkControl)
		.component("LongTextControl", TextControl)
		.component("MarkdownEditorControl", CodeControl)
		.component("PasswordControl", DataControl)
		.component("PercentControl", DataControl)
		.component("PhoneControl", DataControl)
		.component("ReadOnlyControl", DataControl)
		.component("RatingControl", RatingControl)
		.component("SelectControl", SelectControl)
		.component("SignatureControl", SignatureControl)
		.component("SmallTextControl", TextControl)
		.component("TableControl", TableControl)
		.component("TableMultiSelectControl", DataControl)
		.component("TextControl", TextControl)
		.component("TextEditorControl", TextEditorControl)
		.component("TimeControl", DataControl)
		.component("VueComponentControl", DataControl);
}
