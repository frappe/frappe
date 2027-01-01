// On-demand bundle for the form's file preview.
//
// Loads via frappe.require("attachment_preview.bundle.js") the first time a file is
// shown (see form/sidebar/attachments.js), so it stays out of form.bundle.js.
import "./frappe/form/sidebar/attachment_preview.js";
