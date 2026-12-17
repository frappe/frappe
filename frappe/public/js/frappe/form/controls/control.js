import "#desk/frappe/form/controls/base_control.js";
import "#desk/frappe/form/controls/base_input.js";
import "#desk/frappe/form/controls/data.js";
import "#desk/frappe/form/controls/int.js";
import "#desk/frappe/form/controls/float.js";
import "#desk/frappe/form/controls/percent.js";
import "#desk/frappe/form/controls/currency.js";
import "#desk/frappe/form/controls/date.js";
import "#desk/frappe/form/controls/time.js";
import "#desk/frappe/form/controls/datetime.js";
import "#desk/frappe/form/controls/date_range.js";
import "#desk/frappe/form/controls/select.js";
import "#desk/frappe/form/controls/link.js";
import "#desk/frappe/form/controls/dynamic_link.js";
import "#desk/frappe/form/controls/link_combobox.js";
import "#desk/frappe/form/controls/dynamic_link_combobox.js";
import "#desk/frappe/form/controls/text.js";
import "#desk/frappe/form/controls/code.js";
import "#desk/frappe/form/controls/text_editor.js";
import "#desk/frappe/form/controls/comment.js";
import "#desk/frappe/form/controls/check.js";
import "#desk/frappe/form/controls/switch.js";
import "#desk/frappe/form/controls/image.js";
import "#desk/frappe/form/controls/attach.js";
import "#desk/frappe/form/controls/attach_image.js";
import "#desk/frappe/form/controls/table.js";
import "#desk/frappe/form/controls/color.js";
import "#desk/frappe/form/controls/signature.js";
import "#desk/frappe/form/controls/password.js";
import "#desk/frappe/form/controls/button.js";
import "#desk/frappe/form/controls/html.js";
import "#desk/frappe/form/controls/attachment_gallery.js";
import "#desk/frappe/form/controls/markdown_editor.js";
import "#desk/frappe/form/controls/html_editor.js";
import "#desk/frappe/form/controls/heading.js";
import "#desk/frappe/form/controls/autocomplete.js";
import "#desk/frappe/form/controls/autocomplete_combobox.js";
import "#desk/frappe/form/controls/barcode.js";
import "#desk/frappe/form/controls/geolocation.js";
import "#desk/frappe/form/controls/multiselect.js";
import "#desk/frappe/form/controls/multicheck.js";
import "#desk/frappe/form/controls/table_multiselect.js";
import "#desk/frappe/form/controls/multiselect_pills.js";
import "#desk/frappe/form/controls/multiselect_combobox.js";
import "#desk/frappe/form/controls/multiselect_list.js";
import "#desk/frappe/form/controls/rating.js";
import "#desk/frappe/form/controls/duration.js";
import "#desk/frappe/form/controls/icon.js";
import "#desk/frappe/form/controls/phone.js";
import "#desk/frappe/form/controls/vue_component.js";
import "#desk/frappe/form/controls/json.js";

// fieldtypes with a combobox variant behind the System Settings toggle; the email
// composer's "MultiSelect Pills" stays classic, as it builds on the classic pills
const COMBOBOX_FIELDTYPES = new Set([
	"Link",
	"Dynamic Link",
	"Autocomplete",
	"Table MultiSelect",
	"MultiSelectPills",
	"MultiSelect",
]);

frappe.ui.form.make_control = function (opts) {
	var control_class_name = "Control" + opts.df.fieldtype.replace(/ /g, "");
	if (COMBOBOX_FIELDTYPES.has(opts.df.fieldtype) && frappe.ui.form.is_combobox_link_enabled()) {
		control_class_name += "Combobox";
	}
	if (frappe.ui.form[control_class_name]) {
		return new frappe.ui.form[control_class_name](opts);
	} else {
		console.log("Invalid Control Name: " + opts.df.fieldtype);
	}
};
