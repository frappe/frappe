// Copyright (c) 2015, Frappe Technologies Pvt. Ltd. and Contributors
// MIT License. See license.txt

frappe.provide("frappe.ui");

frappe.ui.FileUploader = class FileUploader {
	static UploadOptions = [];
	constructor({
		wrapper,
		method,
		on_success,
		doctype,
		docname,
		fieldname,
		field_doctype,
		files,
		folder,
		restrictions = {},
		upload_notes,
		allow_multiple,
		as_dataurl,
		disable_file_browser,
		dialog_title,
		attach_doc_image,
		frm,
		make_attachments_public,
		allow_web_link,
		allow_take_photo,
		allow_toggle_private,
		allow_toggle_optimize,
		allow_google_drive,
		keep_grid_form_open = false,
		before_other_picker,
	} = {}) {
		frm?.attachments?.max_reached?.(true);

		if (allow_toggle_private === undefined) {
			allow_toggle_private = true;
		}

		const force_private = Boolean(
			doctype && frappe.get_meta(doctype)?.force_private_attachments
		);
		if (force_private) {
			make_attachments_public = 0;
		}

		allow_toggle_private = Boolean(
			allow_toggle_private && !force_private && frappe.utils.can_upload_public_files()
		);
		this.can_toggle_private = allow_toggle_private;

		if (!wrapper) {
			this.make_dialog(dialog_title, keep_grid_form_open);
		} else {
			this.wrapper = wrapper.get ? wrapper.get(0) : wrapper;
		}

		if (restrictions && !restrictions.allowed_file_types) {
			// apply global allow list if present
			let allowed_extensions = frappe.sys_defaults?.allowed_file_extensions;
			if (allowed_extensions) {
				restrictions.allowed_file_types = allowed_extensions
					.split("\n")
					.map((ext) => `.${ext}`);
			}
		}

		const props = {
			show_upload_button: !Boolean(this.dialog),
			doctype,
			docname,
			fieldname,
			field_doctype,
			method,
			folder,
			on_success,
			restrictions,
			upload_notes,
			allow_multiple,
			as_dataurl,
			disable_file_browser,
			attach_doc_image,
			make_attachments_public,
			allow_web_link,
			allow_take_photo,
			allow_toggle_private,
			force_private,
			allow_toggle_optimize,
			allow_google_drive,
			before_other_picker,
			on_drive_cancel: () => frm?.attachments?.new_attachment(),
			additional_upload_handlers: this.constructor.UploadOptions.map((k) => ({
				...k,
				wrappedAction: () =>
					k.action({
						dialog: this.dialog || { hide: () => before_other_picker?.() },
						uploader: this.uploader,
						doctype,
						docname,
						fieldname,
					}),
			})),
		};
		const initial_files = Array.from(files || []);
		const mount = () => {
			const styles = frappe.ui.mount_file_uploader(this, props);
			if (initial_files.length) {
				this.uploader.add_files(initial_files);
			}
			return styles;
		};
		this.ready = frappe.ui.mount_file_uploader
			? Promise.resolve(mount())
			: frappe.require("file_uploader.bundle.js").then(mount);
	}

	upload_files() {
		return this.ready.then(() => this.uploader.upload_files(this.dialog));
	}

	make_dialog(title, keep_grid_form_open) {
		const dialog_opts = {
			title: title || __("Upload"),
			keep_grid_form_open,
			primary_action_label: __("Upload"),
			primary_action_loading_label: __("Uploading"),
			primary_action: () => this.upload_files(),
			on_page_show: () => {
				this.ready.then(() => (this.uploader.wrapper_ready = true));
			},
		};

		// Only add secondary action if user is allowed to toggle privacy
		if (this.can_toggle_private) {
			dialog_opts.secondary_action_label = __("Set all private");
			dialog_opts.secondary_action = () => {
				this.ready.then(() => this.uploader.toggle_all_private());
			};
		}

		this.dialog = new frappe.ui.Dialog(dialog_opts);
		this.dialog.$wrapper.addClass("file-uploader-dialog");

		this.wrapper = this.dialog.body;
		this.dialog.show();
		this.dialog.on("hidden", (_reason, dialog) => dialog.$wrapper.remove());
	}
};
