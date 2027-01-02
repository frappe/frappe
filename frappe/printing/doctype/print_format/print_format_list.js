frappe.listview_settings["Print Format"] = {
	add_fields: ["print_format_builder_beta", "custom_format", "print_format_for", "standard"],

	// Builder formats open in the builder; everything else (custom HTML, JS, raw,
	// Report, Print Designer) keeps the form. Standard builder formats open in the
	// builder only in developer mode — production users get the form and its
	// "Please duplicate this to make changes" guidance.
	get_form_link(doc) {
		if (
			doc.print_format_builder_beta &&
			!doc.custom_format &&
			doc.print_format_for !== "Report" &&
			(doc.standard !== "Yes" || frappe.boot.developer_mode)
		) {
			return `/desk/print-format-builder/${encodeURIComponent(doc.name)}`;
		}
		return `/desk/print-format/${encodeURIComponent(doc.name)}`;
	},

	primary_action() {
		const dev = !!frappe.boot.developer_mode;
		const with_flow = frappe.flow.is_enabled() && frappe.model.can_create("Flow Session");
		const start_with = with_flow ? "Flow" : "Print Format Editor";
		const start_help = {
			Flow: __("Describe it and Flow makes the first version. You can edit it after."),
			"Print Format Editor": __("Build it yourself by placing fields on the page."),
			HTML: __("Write the template by hand."),
		};
		let sample = null;
		// carry the list's active doc_type/report filter into the dialog, like New does
		const active = Object.fromEntries(
			(cur_list?.filter_area?.get() || [])
				.filter((f) => ["doc_type", "report"].includes(f[1]) && f[2] === "=")
				.map((f) => [f[1], f[3]])
		);
		const fields = [
			{
				label: __("Print Format For"),
				fieldname: "print_format_for",
				fieldtype: "Select",
				options: "DocType\nReport",
				default: active.report ? "Report" : "DocType",
				reqd: 1,
			},
			{
				label: __("DocType"),
				fieldname: "doc_type",
				fieldtype: "Link",
				options: "DocType",
				default: active.doc_type || "",
				get_query: () => ({ filters: { istable: 0 } }),
				depends_on: 'eval:doc.print_format_for !== "Report"',
				mandatory_depends_on: 'eval:doc.print_format_for !== "Report"',
			},
			{
				label: __("Report"),
				fieldname: "report",
				fieldtype: "Link",
				options: "Report",
				default: active.report || "",
				depends_on: 'eval:doc.print_format_for === "Report"',
				mandatory_depends_on: 'eval:doc.print_format_for === "Report"',
			},
			{
				label: __("Name"),
				fieldname: "print_format_name",
				fieldtype: "Data",
				reqd: 1,
			},
			{
				// Reports have no visual layout, so they are always HTML
				label: __("Start with"),
				fieldname: "start_with",
				fieldtype: "Select",
				options: [with_flow && "Flow", "Print Format Editor", "HTML"]
					.filter(Boolean)
					.join("\n"),
				default: start_with,
				depends_on: 'eval:doc.print_format_for !== "Report"',
				description: start_help[start_with],
				onchange() {
					this.set_description(start_help[this.get_value()]);
				},
			},
			{
				label: __("What should it look like?"),
				fieldname: "flow_message",
				fieldtype: "Small Text",
				max_height: "80px",
				depends_on: 'eval:doc.start_with === "Flow" && doc.print_format_for !== "Report"',
				description: __("A few words are enough. Leave it empty to let Flow decide."),
			},
			{
				label: __("Templating"),
				fieldname: "print_format_type",
				fieldtype: "Select",
				options: "JS\nJinja",
				default: "JS",
				depends_on: 'eval:doc.print_format_for === "Report"',
				description: __("JS renders in the browser. Jinja renders on the server."),
			},
			{
				fieldtype: "Section Break",
				hide_border: 1,
				depends_on: 'eval:doc.start_with === "Flow" && doc.print_format_for !== "Report"',
			},
			{
				label: __("Sample"),
				fieldname: "flow_sample",
				fieldtype: "Attach",
				description: __("A PDF or photo of a print to follow."),
				options: {
					restrictions: {
						allowed_file_types: [
							".pdf",
							".png",
							".jpg",
							".jpeg",
							".webp",
							".bmp",
							".tiff",
							".tif",
							".gif",
						],
					},
					disable_file_browser: true,
					allow_web_link: false,
					on_success(file) {
						sample = file;
						dialog.set_value("flow_sample", file.file_url);
					},
				},
			},
			{ fieldtype: "Column Break" },
			{
				label: __("Model"),
				fieldname: "flow_model",
				fieldtype: "Select",
				hidden: 1,
			},
		];

		// Standard formats are saved as files in an app — a developer-only concern
		if (dev) {
			fields.push(
				{ fieldtype: "Section Break", hide_border: 1 },
				{
					label: __("Standard"),
					fieldname: "standard",
					fieldtype: "Check",
					default: 0,
					description: __("Ship as files in an app, tracked in git."),
				},
				{
					label: __("Module"),
					fieldname: "module",
					fieldtype: "Link",
					options: "Module Def",
					depends_on: "standard",
					mandatory_depends_on: "standard",
				}
			);
		}

		const dialog = new frappe.ui.Dialog({
			title: __("New Print Format"),
			fields,
			primary_action_label: __("Create"),
			primary_action(values) {
				const for_report = values.print_format_for === "Report";
				const use_html = for_report || values.start_with === "HTML";

				const doc = { doctype: "Print Format", name: values.print_format_name };
				if (for_report) {
					doc.print_format_for = "Report";
					doc.report = values.report;
				} else {
					doc.doc_type = values.doc_type;
				}
				if (use_html) {
					// a custom format can't save with empty HTML, so seed a starter
					doc.custom_format = 1;
					if (for_report) doc.print_format_type = values.print_format_type || "JS";
					doc.html = `<div class="print-format">\n\t<h3>${frappe.utils.escape_html(
						values.print_format_name
					)}</h3>\n</div>`;
				} else {
					doc.print_format_builder_beta = 1;
				}
				if (values.standard) {
					doc.standard = "Yes";
					if (values.module) doc.module = values.module;
				}

				return frappe.db.insert(doc).then((saved) => {
					dialog.hide();
					// only builder formats open the builder; HTML/Report go to the form
					if (doc.print_format_builder_beta) {
						if (values.start_with === "Flow") {
							const file = values.flow_sample ? sample.name : null;
							const target = [saved.name, __(doc.doc_type), values.flow_message];
							const message = values.flow_message
								? __("Design the print format {0} for {1}: {2}", target)
								: file
								? __(
										"Design the print format {0} for {1} like the attached sample",
										target
								  )
								: __("Design the print format {0} for {1}", target);
							frappe.provide("frappe.printing").flow_request = {
								print_format: saved.name,
								message,
								file,
								model: values.flow_model,
							};
						}
						frappe.set_route("print-format-builder", saved.name);
					} else {
						frappe.set_route("Form", "Print Format", saved.name);
					}
				});
			},
		});
		dialog.show();
		if (with_flow) show_flow_models(dialog);
	},
};

async function show_flow_models(dialog) {
	const { models, default_model } = await frappe.xcall("frappe.flow.api.boot");
	if (models.length < 2) return;
	const usual = models.find((model) => model.name === default_model);
	const field = dialog.get_field("flow_model");
	Object.assign(field.df, {
		hidden: 0,
		options: models.map((model) => ({ label: model.title, value: model.name })),
		description: usual
			? __("{0} is the default on this site. Keep it if you are not sure.", [
					frappe.utils.escape_html(usual.title),
			  ])
			: "",
	});
	field.refresh();
	dialog.set_value("flow_model", (usual || models[0]).name);
	dialog.refresh_dependency();
}
