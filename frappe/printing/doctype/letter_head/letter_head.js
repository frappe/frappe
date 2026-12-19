// Copyright (c) 2017, Frappe Technologies and contributors
// For license information, please see license.txt

frappe.ui.form.on("Letter Head", {
	setup(frm) {
		frm.get_field("instructions").html(INSTRUCTIONS);
	},

	refresh(frm) {
		frm.enable_save();

		if (!frappe.boot.developer_mode) {
			if (frm.is_new()) {
				frm.toggle_enable("standard", false);
			}

			if (!frm.is_new() && frm.doc.standard === "Yes") {
				frm.set_intro(__("Please duplicate this to make changes"));
				frm.set_read_only();
				frm.disable_save();
			}
		}

		frm.flag_public_attachments = true;

		if (!frm.is_new()) {
			frm.add_custom_button(__("Preview"), () => preview_letter_head(frm));
		}
	},

	validate: (frm) => {
		["header_script", "footer_script"].forEach((field) => {
			if (!frm.doc[field]) return;

			try {
				eval(frm.doc[field]);
			} catch (e) {
				frappe.throw({
					title: __("Error in Header/Footer Script"),
					indicator: "orange",
					message: '<pre class="small"><code>' + e.stack + "</code></pre>",
				});
			}
		});
	},
});

async function preview_letter_head(frm) {
	if (frm.is_dirty()) {
		frappe.msgprint(__("Save the Letter Head to preview your changes."));
		return;
	}
	const is_html = frm.doc.source === "HTML" || frm.doc.footer_source === "HTML";
	const doctypes = is_html
		? await frappe.xcall(
				"frappe.printing.doctype.letter_head.letter_head.get_preview_doctypes"
		  )
		: [];
	const dialog = new frappe.ui.Dialog({
		title: __("Preview"),
		size: "extra-large",
		fields: [
			{
				fieldtype: "Select",
				fieldname: "preview_doctype",
				label: __("Preview with"),
				options: doctypes,
				default: doctypes[0],
				hidden: !doctypes.length,
				change: () => select_latest_record(frm, dialog),
			},
			{ fieldtype: "Column Break" },
			{
				fieldtype: "Dynamic Link",
				fieldname: "preview_name",
				label: __("Record"),
				get_options: () => dialog.get_value("preview_doctype"),
				hidden: !doctypes.length,
				change: () => render_letter_head_preview(frm, dialog),
			},
			{ fieldtype: "Section Break" },
			{ fieldtype: "HTML", fieldname: "preview" },
		],
	});
	dialog.show();
	if (doctypes.length) {
		select_latest_record(frm, dialog);
	} else {
		render_letter_head_preview(frm, dialog);
	}
}

async function select_latest_record(frm, dialog) {
	const doctype = dialog.get_value("preview_doctype");
	const [latest] = doctype
		? await frappe.db.get_list(doctype, {
				fields: ["name"],
				order_by: "creation desc",
				limit: 1,
		  })
		: [];
	if (dialog.get_value("preview_doctype") !== doctype) return;
	const name = latest?.name || "";
	if (dialog.get_value("preview_name") === name) {
		render_letter_head_preview(frm, dialog);
	} else {
		dialog.set_value("preview_name", name);
	}
}

function render_letter_head_preview(frm, dialog) {
	const doctype = dialog.get_value("preview_doctype");
	const name = dialog.get_value("preview_name");
	frappe.call({
		method: "frappe.utils.print_format.render_letterhead_for_print",
		args: {
			letterhead: frm.doc.name,
			doctype: name ? doctype : null,
			name: name || null,
		},
		callback: ({ message }) => {
			if (
				dialog.get_value("preview_doctype") !== doctype ||
				dialog.get_value("preview_name") !== name
			) {
				return;
			}
			const { header = "", footer = "" } = message || {};
			const is_rtl = frappe.utils.is_rtl();
			const print_css = frappe.assets.bundled_asset("print.bundle.css", is_rtl);
			const print_style = (frappe.boot.print_css || "").replace(/<\//g, "<\\/");
			const $iframe = $(`<iframe class="letter-head-preview" sandbox=""></iframe>`);
			$iframe[0].srcdoc = `<!DOCTYPE html>
<html lang="${frappe.boot.lang}" dir="${is_rtl ? "rtl" : "ltr"}">
	<head>
		<link href="${frappe.urllib.get_base_url()}${print_css}" rel="stylesheet">
		<style>${print_style}</style>
		<style>
			.print-format { display: flex; flex-direction: column; }
			.letter-head-footer { margin-top: auto; }
		</style>
	</head>
	<body>
		<div class="print-format">
			<div class="letter-head">${header}</div>
			<div class="letter-head-footer">${footer}</div>
		</div>
	</body>
</html>`;
			dialog.fields_dict.preview.$wrapper.html($iframe);
		},
	});
}

const INSTRUCTIONS = `<h4>${__("Letter Head Scripts")}</h4>
<p>${__("Header/Footer scripts can be used to add dynamic behaviours.")}</p>
<pre>
<code>
// ${__(
	"The following Header Script will add the current date to an element in 'Header HTML' with class 'header-content'"
)}
var el = document.getElementsByClassName("header-content");
if (el.length > 0) {
	el[0].textContent += " " + new Date().toGMTString();
}
</code>
</pre>
<p>${__("In the PDF, these classes are filled in on every page:")}</p>
<pre>
<code>
&lt;span class="page"&gt;&lt;/span&gt; / &lt;span class="topage"&gt;&lt;/span&gt;
</code>
</pre>`;
