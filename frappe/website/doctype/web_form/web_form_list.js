// Mirrors WebsiteGenerator.scrub so the portal serves the route.
function scrub_route(title) {
	return title
		.toLowerCase()
		.replace(/[~!@#$%^&*+()<>,."'?]/g, "")
		.replace(/[:/]/g, "-")
		.split(/\s+/)
		.filter(Boolean)
		.join("-")
		.replace(/-+/g, "-")
		.slice(0, 140)
		.replace(/_/g, "-");
}

frappe.listview_settings["Web Form"] = {
	add_fields: ["title", "published"],
	get_indicator: function (doc) {
		if (doc.published) {
			return [__("Published"), "green", "published,=,1"];
		} else {
			return [__("Not Published"), "gray", "published,=,0"];
		}
	},
	primary_action() {
		this.new_web_form_dialog();
	},

	new_web_form_dialog() {
		let route_edited = false;
		let can_create_doctype = frappe.model.can_create("DocType");

		let dialog = new frappe.ui.Dialog({
			title: __("New Web Form"),
			fields: [
				{
					label: __("Title"),
					fieldname: "title",
					fieldtype: "Data",
					reqd: 1,
					onchange() {
						if (route_edited) return;
						let title = dialog.get_value("title") || "";
						dialog.set_value("route", scrub_route(title));
					},
				},
				{
					label: __("Route"),
					fieldname: "route",
					fieldtype: "Data",
					onchange() {
						let title = dialog.get_value("title") || "";
						let route = dialog.get_value("route") || "";
						route_edited = route !== scrub_route(title);
						if (!route) {
							route_edited = false;
							if (title) dialog.fields_dict.title.df.onchange();
						}
					},
				},
				{
					label: can_create_doctype
						? __("Select DocType (optional)")
						: __("Select DocType"),
					fieldname: "doc_type",
					fieldtype: "Link",
					options: "DocType",
					reqd: !can_create_doctype,
					onchange() {
						let doc_type = dialog.get_value("doc_type");
						if (!doc_type) return;
						frappe.db
							.get_value("DocType", doc_type, "module")
							.then((r) => dialog.set_value("module", r.message?.module));
					},
				},
				{
					label: __("Is standard"),
					fieldname: "is_standard",
					fieldtype: "Check",
					description: __(
						frappe.meta.get_docfield("Web Form", "is_standard")?.description || ""
					),
					hidden: !frappe.boot.developer_mode,
				},
				{
					label: __("Module"),
					fieldname: "module",
					fieldtype: "Link",
					options: "Module Def",
					depends_on: "eval:doc.is_standard",
					mandatory_depends_on: "eval:doc.is_standard && !doc.doc_type",
				},
				{
					label: __("Banner Image"),
					fieldname: "banner_image",
					fieldtype: "Attach Image",
					options: { make_attachments_public: 1 },
				},
				{
					label: __("Description"),
					fieldname: "introduction_text",
					fieldtype: "Text Editor",
					max_height: "150px",
				},
			],
			primary_action_label: __("Save"),
			primary_action(values) {
				return frappe.db.insert({ doctype: "Web Form", ...values }).then(
					(doc) => {
						dialog.hide();
						frappe.set_route("Form", "Web Form", doc.name);
					},
					// frappe.call already showed the server error
					() => {}
				);
			},
			secondary_action_label: __("Edit Full Form"),
			secondary_action() {
				// route_options would drop title, a no_copy field
				let values = dialog.get_values(true);
				dialog.hide();
				frappe.new_doc("Web Form", null, (doc) => Object.assign(doc, values));
			},
		});
		dialog.show();
	},
};
