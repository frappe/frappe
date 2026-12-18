import { h } from "vue";

export default {
	name: "ImageUploadControl",
	props: {
		modelValue: { type: String, default: "" },
	},
	emits: ["update:modelValue"],
	setup(props, { emit }) {
		function upload() {
			new frappe.ui.FileUploader({
				folder: "Home/Attachments",
				restrictions: { allowed_file_types: ["image/*"] },
				make_attachments_public: true,
				on_success: (file_doc) => emit("update:modelValue", file_doc.file_url),
			});
		}
		return () =>
			h("div", { class: "pfb-image-upload" }, [
				h("input", {
					type: "text",
					class: "form-control form-control-sm pfb-insp-input",
					placeholder: __("Image URL"),
					value: props.modelValue,
					onChange: (e) => emit("update:modelValue", e.target.value.trim()),
				}),
				h("button", {
					class: "es-button",
					"data-size": "xs",
					"data-variant": "ghost",
					title: __("Upload Image"),
					onClick: upload,
					innerHTML: frappe.utils.icon("upload", "xs"),
				}),
			]);
	},
};
