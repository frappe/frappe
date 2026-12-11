frappe.ui.form.on("File", {
	refresh: function (frm) {
		if (frm.doc.file_url) {
			frm.add_custom_button(__("View File"), () => window.open(get_file_link(frm.doc)));
		}

		if (!frm.doc.is_folder) {
			// add download button
			frm.add_custom_button(__("Download"), () => frm.trigger("download"));
		}

		if (!frm.doc.is_private) {
			frm.dashboard.set_headline(
				__("This file is public. It can be accessed without authentication."),
				"orange"
			);
		}

		frm.toggle_display("preview", false);

		// preview different file types
		frm.trigger("preview_file");

		let is_optimizable_file_type = /\.(gif|jpg|jpeg|tiff|png|pdf)$/i.test(frm.doc.file_name);
		let is_optimizable =
			!frm.doc.is_folder && is_optimizable_file_type && frm.doc.file_size > 0;

		// add optimize button
		is_optimizable && frm.add_custom_button(__("Optimize"), () => frm.trigger("optimize"));

		// add unzip button
		if (frm.doc.file_name && frm.doc.file_name.split(".").splice(-1)[0] === "zip") {
			frm.add_custom_button(__("Unzip"), () => frm.trigger("unzip"));
		}

		if (!frappe.utils.can_upload_public_files() && frm.doc.is_private) {
			frm.set_df_property("is_private", "read_only", 1);
			frm.set_df_property(
				"is_private",
				"description",
				__("Only System Managers can make this file public.")
			);
		}

		if (frm.doc.attached_to_name) {
			const field = frm.get_field("attached_to_name");
			field.$input_wrapper
				.find(".control-value")
				.html(
					`${frappe.utils.get_form_link(
						frm.doc.attached_to_doctype,
						frm.doc.attached_to_name,
						true
					)}`
				);
		}
	},

	preview_file: function (frm) {
		const { file_url, file_name, file_type } = frm.doc;
		if (!file_url) return;

		let $preview = "";
		const file_extension = file_type?.toLowerCase();
		const full_file_url = get_file_link(frm.doc);
		const src_url = frappe.utils.escape_html(full_file_url);

		if (frappe.utils.is_image_file(file_name) || frappe.utils.is_image_file(full_file_url)) {
			$preview = $(`<div class="img_preview">
				<img
					class="img-responsive"
					style="max-width: 500px";
					src="${src_url}"
					onerror="${frm.toggle_display("preview", false)}"
				/>
			</div>`);
		} else if (
			frappe.utils.is_video_file(file_name) ||
			frappe.utils.is_video_file(full_file_url)
		) {
			$preview = $(`<div class="img_preview">
				<video width="480" height="320" controls>
					<source src="${src_url}">
					${__("Your browser does not support the video element.")}
				</video>
			</div>`);
		} else if (file_extension === "pdf") {
			$preview = $(`<div class="img_preview">
				<object style="background:#323639;" width="100%">
					<embed
						style="background:#323639;"
						width="100%"
						height="1190"
						src="${src_url}" type="application/pdf"
					>
				</object>
			</div>`);
		} else if (file_extension === "mp3") {
			$preview = $(`<div class="img_preview">
				<audio width="480" height="60" controls>
					<source src="${src_url}" type="audio/mpeg">
					${__("Your browser does not support the audio element.")}
				</audio >
			</div>`);
		}

		if ($preview) {
			frm.toggle_display("preview", true);
			frm.get_field("preview_html").$wrapper.html($preview);
		}
	},

	download: function (frm) {
		// create temporary link element to simulate a download click
		var link = document.createElement("a");
		link.href = get_file_link(frm.doc);
		link.download = frm.doc.file_name;
		link.style.display = "none";

		document.body.appendChild(link);
		link.click();
		document.body.removeChild(link);
	},

	optimize: function (frm) {
		frappe.show_alert(__("Optimizing file..."));
		frm.call("optimize_file").then(() => {
			frappe.show_alert(__("File optimized"));
		});
	},

	unzip: function (frm) {
		frappe.call({
			method: "frappe.core.api.file.unzip_file",
			args: {
				name: frm.doc.name,
			},
			callback: function () {
				frappe.set_route("List", "File");
			},
		});
	},
});

function get_file_link({ file_url, name }) {
	if (!file_url.startsWith("/files/") && !file_url.startsWith("/private/files/")) {
		return file_url;
	}

	const path = file_url.split("/").map(encodeURIComponent).join("/");
	return file_url.startsWith("/private/files/") ? `${path}?fid=${name}` : path;
}
