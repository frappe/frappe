import makeFileUploader from "./FileUploader.js";

export default function installFileUploader(Vue, Cropper, createPopper) {
	// Load styles even when the uploader is mounted directly by another app.
	const styles = frappe.require("/assets/frappe/js/frappe/file_uploader/file_uploader.css");
	const { createApp, watch } = Vue;
	const FileUploaderComponent = makeFileUploader(Vue, Cropper, createPopper);
	frappe.ui.mount_file_uploader = function (file_uploader, props) {
		const app = createApp(FileUploaderComponent, props);
		SetVueGlobals(app);
		file_uploader.uploader = app.mount(file_uploader.wrapper);

		if (!file_uploader.dialog) {
			file_uploader.uploader.wrapper_ready = true;
		}

		watch(
			() => file_uploader.uploader.files,
			(files) => {
				let all_private = files.every((file) => file.private);
				if (file_uploader.dialog && file_uploader.can_toggle_private) {
					file_uploader.dialog.set_secondary_action_label(
						all_private ? __("Set all public") : __("Set all private")
					);
				}
			},
			{ deep: true }
		);

		watch(
			() => file_uploader.uploader.close_dialog,
			(close_dialog) => {
				if (close_dialog) {
					file_uploader.dialog && file_uploader.dialog.hide();
				}
			}
		);

		watch(
			() => file_uploader.uploader.hide_dialog_footer,
			(hide_dialog_footer) => {
				if (!file_uploader.dialog) return;
				file_uploader.dialog.footer.toggleClass("hide", hide_dialog_footer);
				file_uploader.dialog.set_static_backdrop(hide_dialog_footer);
			}
		);
		return styles;
	};
}
