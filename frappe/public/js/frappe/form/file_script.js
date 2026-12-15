frappe.ui.form.file_script = {
	refresh(frm, fieldname) {
		if (frm.is_new()) {
			frm.saved_script_source = null;
			frm.saved_script_name = null;
		} else if (!frm.is_dirty() || frm.saved_script_name !== frm.doc.name) {
			frm.saved_script_source = frm.doc.script_source;
			frm.saved_script_name = frm.doc.name;
		}
		this.toggle(frm, fieldname);
		if (frm.is_new() && frm.doc.__onload?.is_file_script_allowed === undefined) {
			frappe
				.xcall("frappe.model.file_script.is_file_script_allowed", undefined, "GET")
				.then((is_allowed) => {
					frm.doc.__onload = { ...frm.doc.__onload, is_file_script_allowed: is_allowed };
					this.toggle(frm, fieldname);
				});
		}

		const editor_url = frm.doc.script_source === "File" && frm.doc.__onload?.editor_url;
		const is_embedded = Boolean(editor_url && frm.doc.__onload.is_editor_embeddable);
		if (editor_url && !is_embedded) {
			frm.add_custom_button(__("Open in Editor"), () =>
				window.open(editor_url, "_blank", "noopener,noreferrer")
			);
		}
		this.embed_editor(frm, fieldname, is_embedded && editor_url);
	},

	embed_editor(frm, fieldname, editor_url) {
		const $wrapper = frm.fields_dict[fieldname].$wrapper;
		$wrapper.find(".file-script-editor").remove();
		$wrapper.toggleClass("has-file-script-editor", Boolean(editor_url));
		if (editor_url) {
			$(`<iframe class="file-script-editor"></iframe>`)
				.attr({ src: `${editor_url}&panel=`, title: __("Script Editor") })
				.appendTo($wrapper);
		}
	},

	script_source(frm, fieldname) {
		const moving_to_file =
			!frm.is_new() &&
			frm.saved_script_source !== "File" &&
			frm.doc.script_source === "File";
		if (!moving_to_file) {
			this.toggle(frm, fieldname);
			return;
		}
		frappe.confirm(
			__(
				"Switching to File moves this script's code to the server and cannot be undone. Continue?"
			),
			() => this.toggle(frm, fieldname),
			() => frm.set_value("script_source", frm.saved_script_source || "Database")
		);
	},

	toggle(frm, fieldname) {
		const is_file = frm.doc.script_source === "File";
		frm.toggle_display(
			"script_source",
			is_file || Boolean(frm.doc.__onload?.is_file_script_allowed)
		);
		frm.set_df_property(fieldname, "read_only", is_file ? 1 : 0);
		frm.set_df_property(
			"script_source",
			"read_only",
			frm.saved_script_source === "File" ? 1 : 0
		);
		if (is_file && frm.doc.__onload?.file_path) {
			frm.set_intro(
				__("This script's code lives on the server at {0}. Edit it there.", [
					frm.doc.__onload.file_path,
				]),
				"blue"
			);
		}
	},
};
