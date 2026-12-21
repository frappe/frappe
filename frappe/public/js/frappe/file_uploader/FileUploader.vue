<template>
	<div
		class="file-uploader"
		@dragover.prevent="dragover"
		@dragleave.prevent="dragleave"
		@drop.prevent="dropfiles"
	>
		<div
			class="file-upload-area"
			v-show="files.length === 0 && !show_file_browser && !show_web_link"
		>
			<div v-if="!is_dragging">
				<div class="text-center">
					{{ __("Drag and drop files here or upload from") }}
				</div>
				<div class="mt-3 text-center">
					<button class="btn-file-upload" @click="browse_files">
						<svg
							width="30"
							height="30"
							viewBox="0 0 30 30"
							fill="none"
							xmlns="http://www.w3.org/2000/svg"
						>
							<circle cx="15" cy="15" r="15" fill="var(--subtle-fg)" />
							<path
								d="M13.5 22V19"
								stroke="var(--text-color)"
								stroke-linecap="round"
								stroke-linejoin="round"
							/>
							<path
								d="M16.5 22V19"
								stroke="var(--text-color)"
								stroke-linecap="round"
								stroke-linejoin="round"
							/>
							<path
								d="M10.5 22H19.5"
								stroke="var(--text-color)"
								stroke-linecap="round"
								stroke-linejoin="round"
							/>
							<path
								d="M7.5 16H22.5"
								stroke="var(--text-color)"
								stroke-linecap="round"
								stroke-linejoin="round"
							/>
							<path
								d="M21 8H9C8.17157 8 7.5 8.67157 7.5 9.5V17.5C7.5 18.3284 8.17157 19 9 19H21C21.8284 19 22.5 18.3284 22.5 17.5V9.5C22.5 8.67157 21.8284 8 21 8Z"
								stroke="var(--text-color)"
								stroke-linecap="round"
								stroke-linejoin="round"
							/>
						</svg>
						<div class="mt-1">{{ __("My Device") }}</div>
					</button>
					<input
						type="file"
						class="hidden"
						ref="file_input"
						@change="on_file_input"
						:multiple="allow_multiple"
						:accept="(restrictions.allowed_file_types || []).join(', ')"
					/>
					<button
						class="btn-file-upload"
						v-if="!disable_file_browser"
						@click="show_file_browser = true"
					>
						<svg
							width="30"
							height="30"
							viewBox="0 0 30 30"
							fill="none"
							xmlns="http://www.w3.org/2000/svg"
						>
							<circle cx="15" cy="15" r="15" fill="var(--subtle-fg)" />
							<path
								d="M13.0245 11.5H8C7.72386 11.5 7.5 11.7239 7.5 12V20C7.5 21.1046 8.39543 22 9.5 22H20.5C21.6046 22 22.5 21.1046 22.5 20V14.5C22.5 14.2239 22.2761 14 22 14H15.2169C15.0492 14 14.8926 13.9159 14.8 13.776L13.4414 11.724C13.3488 11.5841 13.1922 11.5 13.0245 11.5Z"
								stroke="var(--text-color)"
								stroke-miterlimit="10"
								stroke-linecap="square"
							/>
							<path
								d="M8.87939 9.5V8.5C8.87939 8.22386 9.10325 8 9.37939 8H20.6208C20.8969 8 21.1208 8.22386 21.1208 8.5V12"
								stroke="var(--text-color)"
								stroke-miterlimit="10"
								stroke-linecap="round"
								stroke-linejoin="round"
							/>
						</svg>
						<div class="mt-1">{{ __("Library") }}</div>
					</button>
					<button
						class="btn-file-upload"
						v-if="allow_web_link"
						@click="show_web_link = true"
					>
						<svg
							width="30"
							height="30"
							viewBox="0 0 30 30"
							fill="none"
							xmlns="http://www.w3.org/2000/svg"
						>
							<circle cx="15" cy="15" r="15" fill="var(--subtle-fg)" />
							<path
								d="M12.0469 17.9543L17.9558 12.0454"
								stroke="var(--text-color)"
								stroke-linecap="round"
								stroke-linejoin="round"
							/>
							<path
								d="M13.8184 11.4547L15.7943 9.47873C16.4212 8.85205 17.2714 8.5 18.1578 8.5C19.0443 8.5 19.8945 8.85205 20.5214 9.47873V9.47873C21.1481 10.1057 21.5001 10.9558 21.5001 11.8423C21.5001 12.7287 21.1481 13.5789 20.5214 14.2058L18.5455 16.1818"
								stroke="var(--text-color)"
								stroke-linecap="round"
								stroke-linejoin="round"
							/>
							<path
								d="M11.4547 13.8184L9.47873 15.7943C8.85205 16.4212 8.5 17.2714 8.5 18.1578C8.5 19.0443 8.85205 19.8945 9.47873 20.5214V20.5214C10.1057 21.1481 10.9558 21.5001 11.8423 21.5001C12.7287 21.5001 13.5789 21.1481 14.2058 20.5214L16.1818 18.5455"
								stroke="var(--text-color)"
								stroke-linecap="round"
								stroke-linejoin="round"
							/>
						</svg>
						<div class="mt-1">{{ __("Link") }}</div>
					</button>
					<button v-if="allow_take_photo" class="btn-file-upload" @click="capture_image">
						<svg
							width="30"
							height="30"
							viewBox="0 0 30 30"
							fill="none"
							xmlns="http://www.w3.org/2000/svg"
						>
							<circle cx="15" cy="15" r="15" fill="var(--subtle-fg)" />
							<path
								d="M11.5 10.5H9.5C8.67157 10.5 8 11.1716 8 12V20C8 20.8284 8.67157 21.5 9.5 21.5H20.5C21.3284 21.5 22 20.8284 22 20V12C22 11.1716 21.3284 10.5 20.5 10.5H18.5L17.3 8.9C17.1111 8.64819 16.8148 8.5 16.5 8.5H13.5C13.1852 8.5 12.8889 8.64819 12.7 8.9L11.5 10.5Z"
								stroke="var(--text-color)"
								stroke-linejoin="round"
							/>
							<circle cx="15" cy="16" r="2.5" stroke="var(--text-color)" />
						</svg>
						<div class="mt-1">{{ __("Camera") }}</div>
					</button>
					<button
						v-if="allow_google_drive && google_drive_settings.enabled"
						class="btn-file-upload"
						@click="show_google_drive_picker"
					>
						<svg width="30" height="30">
							<image
								href="/assets/frappe/icons/social/google_drive.svg"
								width="30"
								height="30"
							/>
						</svg>
						<div class="mt-1">{{ __("Google Drive") }}</div>
					</button>
					<template v-for="option in additional_upload_handlers">
						<button class="btn-file-upload" @click="option.wrappedAction">
							<svg
								v-if="typeof option.icon === 'string'"
								v-html="option.icon"
								width="30"
								height="30"
							/>
							<component
								v-else-if="option.icon"
								:is="option.icon"
								width="30"
								height="30"
							/>
							<div class="mt-1">{{ option.label }}</div>
						</button>
					</template>
				</div>
				<div class="mt-3 text-center" v-if="upload_notes">
					{{ upload_notes }}
				</div>
			</div>
			<div v-else>
				{{ __("Drop files here") }}
			</div>
		</div>
		<div
			class="file-preview-area"
			v-show="files.length && !show_file_browser && !show_web_link"
		>
			<div class="file-preview-container" v-if="!show_image_cropper">
				<FilePreview
					v-for="(file, i) in files"
					:key="file.name"
					:file="file"
					:allow_toggle_private="allow_toggle_private"
					:private_hint="private_hint"
					:allow_toggle_optimize="allow_toggle_optimize"
					@remove="remove_file(file)"
					@toggle_private="file.private = !file.private"
					@toggle_optimize="file.optimize = !file.optimize"
					@toggle_image_cropper="toggle_image_cropper(i)"
				/>
			</div>
			<button
				v-if="can_upload && allow_multiple"
				class="btn btn-default btn-sm mt-2"
				@click="browse_files"
			>
				{{ __("Add more") }}
			</button>
		</div>
		<ImageCropper
			v-if="show_image_cropper && wrapper_ready"
			:file="files[crop_image_with_index]"
			:fixed_aspect_ratio="restrictions.crop_image_aspect_ratio"
			@toggle_image_cropper="toggle_image_cropper(-1)"
		/>
		<FileBrowser
			ref="file_browser"
			v-if="show_file_browser && !disable_file_browser"
			@hide-browser="show_file_browser = false"
		/>
		<WebLink ref="web_link" v-if="show_web_link" @hide-web-link="show_web_link = false" />
		<div class="flex items-center justify-end mt-3" v-if="can_upload">
			<button class="btn btn-primary btn-sm" @click="upload_from_button">
				<span v-if="show_file_browser || show_web_link">
					{{ __("Upload") }}
				</span>
				<span v-else-if="pending_files.length === 1">
					{{ __("Upload file") }}
				</span>
				<span v-else>
					{{ __("Upload {0} files", [pending_files.length]) }}
				</span>
			</button>
		</div>
	</div>
</template>

<script setup>
import { computed, ref, watch } from "vue";
import FilePreview from "./FilePreview.vue";
import FileBrowser from "./FileBrowser.vue";
import WebLink from "./WebLink.vue";
import GoogleDrivePicker from "../../integrations/google_drive_picker";
import ImageCropper from "./ImageCropper.vue";

// props
const props = defineProps({
	show_upload_button: {
		default: true,
	},
	disable_file_browser: {
		default: false,
	},
	allow_multiple: {
		default: true,
	},
	as_dataurl: {
		default: false,
	},
	doctype: {
		default: null,
	},
	docname: {
		default: null,
	},
	fieldname: {
		default: null,
	},
	field_doctype: {
		default: null,
	},
	folder: {
		default: "Home",
	},
	method: {
		default: null,
	},
	on_success: {
		default: null,
	},
	make_attachments_public: {
		default: null,
	},
	restrictions: {
		default: () => ({
			max_file_size: null, // 2048 -> 2KB
			max_number_of_files: null,
			allowed_file_types: [], // ['image/*', 'video/*', '.jpg', '.gif', '.pdf'],
			crop_image_aspect_ratio: null, // 1, 16 / 9, 4 / 3, NaN (free)
		}),
	},
	attach_doc_image: {
		default: false,
	},
	upload_notes: {
		default: null, // "Images or video, upto 2MB"
	},
	allow_web_link: {
		default: true,
	},
	allow_take_photo: {
		default: true,
	},
	allow_toggle_private: {
		default: true,
	},
	force_private: {
		default: false,
	},
	allow_toggle_optimize: {
		default: true,
	},
	allow_google_drive: {
		default: true,
	},
	before_other_picker: {
		default: null,
	},
	additional_upload_handlers: {
		default: [],
	},
});

// variables
let files = ref([]);
let file_input = ref(null);
let file_browser = ref(null);
let web_link = ref(null);
let is_dragging = ref(false);
let currently_uploading = ref(-1);
let show_file_browser = ref(false);
let show_web_link = ref(false);
let show_image_cropper = ref(false);
let crop_image_with_index = ref(-1);
let close_dialog = ref(false);
let hide_dialog_footer = ref(false);
let allow_take_photo = ref(false);
let google_drive_settings = ref({
	enabled: false,
});
let wrapper_ready = ref(false);

// created
if (props.allow_take_photo) {
	allow_take_photo.value = window.navigator.mediaDevices;
}

if (frappe.user_id !== "Guest" && props.allow_google_drive) {
	frappe.call({
		// method only available after login
		method: "frappe.integrations.doctype.google_settings.google_settings.get_file_picker_settings",
		callback: (resp) => {
			if (!resp.exc) {
				google_drive_settings.value = resp.message;
			}
		},
	});
}
if (props.restrictions.max_file_size == null) {
	frappe.call("frappe.core.api.file.get_max_file_size").then((res) => {
		props.restrictions.max_file_size = Number(res.message);
	});
}
if (props.restrictions.max_number_of_files == null && props.doctype) {
	props.restrictions.max_number_of_files = frappe.get_meta(props.doctype)?.max_attachments;
}

// methods
function dragover() {
	is_dragging.value = true;
}
function dragleave() {
	is_dragging.value = false;
}
function dropfiles(e) {
	is_dragging.value = false;
	add_files(e.dataTransfer.files);
}
function browse_files() {
	file_input.value.click();
}
function on_file_input(e) {
	add_files(file_input.value.files);
}
function remove_file(file) {
	files.value = files.value.filter((f) => f !== file);
	if (file_input.value) file_input.value.value = "";
}
function toggle_image_cropper(index) {
	crop_image_with_index.value = show_image_cropper.value ? -1 : index;
	hide_dialog_footer.value = !show_image_cropper.value;
	show_image_cropper.value = !show_image_cropper.value;
}
function toggle_all_private() {
	let flag;
	let private_values = files.value.filter((file) => file.private);
	if (private_values.length < files.value.length) {
		// there are some private and some public
		// set all to private
		flag = true;
	} else {
		// all are private, set all to public
		flag = false;
	}
	files.value = files.value.map((file) => {
		file.private = flag;
		return file;
	});
}
function show_max_files_number_warning(file) {
	console.warn(
		`File skipped because it exceeds the allowed specified limit of ${max_number_of_files} uploads`,
		file
	);
	if (props.doctype) {
		MSG = __('File "{0}" was skipped because only {1} uploads are allowed for DocType "{2}"', [
			file.name,
			max_number_of_files,
			props.doctype,
		]);
	} else {
		MSG = __('File "{0}" was skipped because only {1} uploads are allowed', [
			file.name,
			max_number_of_files,
		]);
	}
	frappe.show_alert({
		message: MSG,
		indicator: "orange",
	});
}
function add_files(file_array) {
	let _files = Array.from(file_array)
		.filter(check_restrictions)
		.map((file) => {
			let is_image = file.type.startsWith("image");
			let size_kb = file.size / 1024;
			return {
				file_obj: file,
				cropper_file: file,
				crop_box_data: null,
				optimize: size_kb > 200 && is_image && !file.type.includes("svg"),
				name: file.name,
				doc: null,
				progress: 0,
				total: 0,
				failed: false,
				request_succeeded: false,
				error_message: null,
				uploading: false,
				private: !props.make_attachments_public || !frappe.utils.can_upload_public_files(),
			};
		});

	// pop extra files as per FileUploader.restrictions.max_number_of_files
	max_number_of_files = props.restrictions.max_number_of_files;
	if (max_number_of_files && _files.length > max_number_of_files) {
		_files.slice(max_number_of_files).forEach((file) => {
			show_max_files_number_warning(file, props.doctype);
		});

		_files = _files.slice(0, max_number_of_files);
	}

	files.value = files.value.concat(_files);
	// if only one file is allowed and crop_image_aspect_ratio is set, open cropper immediately
	if (
		files.value.length === 1 &&
		!props.allow_multiple &&
		props.restrictions.crop_image_aspect_ratio != null
	) {
		if (!files.value[0].file_obj.type.includes("svg")) {
			toggle_image_cropper(0);
		}
	}
}
function check_restrictions(file) {
	let { max_file_size, allowed_file_types = [] } = props.restrictions;

	let is_correct_type = true;
	let valid_file_size = true;

	if (allowed_file_types && allowed_file_types.length) {
		is_correct_type = allowed_file_types.some((type) => {
			// is this is a mime-type
			if (type.includes("/")) {
				if (!file.type) return false;
				return file.type.match(type);
			}

			// otherwise this is likely an extension
			if (type[0] === ".") {
				return file.name.toLowerCase().endsWith(type.toLowerCase());
			}
			return false;
		});
	}

	if (max_file_size && file.size != null) {
		valid_file_size = file.size < max_file_size;
	}

	if (!is_correct_type) {
		console.warn("File skipped because of invalid file type", file);
		frappe.show_alert({
			message: __('File "{0}" was skipped because of invalid file type', [file.name]),
			indicator: "orange",
		});
	}
	if (!valid_file_size) {
		console.warn("File skipped because of invalid file size", file.size, file);
		frappe.show_alert({
			message: __('File "{0}" was skipped because size exceeds {1} MB', [
				file.name,
				max_file_size / (1024 * 1024),
			]),
			indicator: "orange",
		});
	}

	return is_correct_type && valid_file_size;
}

function upload_files() {
	let promise;
	if (show_file_browser.value) {
		promise = upload_via_file_browser();
	} else if (show_web_link.value) {
		promise = upload_via_web_link();
	} else if (props.as_dataurl) {
		promise = return_as_dataurl();
	} else if (!files.value.length) {
		frappe.msgprint(__("Please select a file first."));
		promise = Promise.reject();
	} else {
		promise = frappe.run_serially(
			pending_files.value.map((file) => () => upload_file(file, files.value.indexOf(file)))
		);
	}
	return promise;
}
function upload_from_button() {
	// the error is already on screen; the button comes back for another try
	Promise.resolve(upload_files()).catch(() => (currently_uploading.value = -1));
}
function upload_via_file_browser() {
	let selected_file = file_browser.value.selected_node;
	if (!selected_file.value) {
		frappe.msgprint(__("Click on a file to select it."));
		close_dialog.value = true;
		return Promise.reject();
	}
	close_dialog.value = true;
	return upload_file({
		library_file_name: selected_file.value,
	});
}
function upload_via_web_link() {
	let file_url = web_link.value.url;
	if (!file_url) {
		web_link.value.invalid_input(__("Please enter a valid URL"));
		return Promise.reject();
	}
	try {
		file_url = decodeURI(file_url);
	} catch (error) {
		var error_message = error.message;
		web_link.value.invalid_input(__(error_message));
		return Promise.reject();
	}
	return upload_file({
		file_url,
	});
}
function return_as_dataurl() {
	let promises = files.value.map((file) =>
		frappe.dom.file_to_base64(file.file_obj).then((dataurl) => {
			file.dataurl = dataurl;
			props.on_success && props.on_success(file);
		})
	);
	close_dialog.value = true;
	return Promise.all(promises);
}
async function upload_file(file, i) {
	currently_uploading.value = i;
	file.failed = false;
	file.error_message = null;

	const CHUNK_SIZE = frappe.boot.file_chunk_size || 25 * 1024 * 1024;

	const use_chunks = file.file_obj && file.file_obj.size > CHUNK_SIZE;
	const total_chunks = use_chunks ? Math.ceil(file.file_obj.size / CHUNK_SIZE) : 1;

	const send_chunk = (chunk_blob, chunk_index, chunk_byte_offset) => {
		return new Promise((resolve, reject) => {
			let xhr = new XMLHttpRequest();

			xhr.upload.addEventListener("loadstart", () => {
				file.uploading = true;
			});
			xhr.upload.addEventListener("progress", (e) => {
				if (e.lengthComputable) {
					file.progress = chunk_byte_offset + e.loaded;
					file.total = file.file_obj?.size || e.total;
				}
			});
			xhr.upload.addEventListener("load", () => {
				if (chunk_index === total_chunks - 1) {
					file.uploading = false;
				}
			});
			xhr.addEventListener("error", () => {
				file.failed = true;
				reject();
			});
			xhr.onreadystatechange = () => {
				if (xhr.readyState !== XMLHttpRequest.DONE) return;

				if (xhr.status === 200) {
					resolve();
					// Only the last chunk returns a meaningful response
					if (chunk_index === total_chunks - 1) {
						file.request_succeeded = true;
						let r = null;
						let file_doc = null;
						try {
							r = JSON.parse(xhr.responseText);
							if (r.message?.doctype === "File") {
								file_doc = r.message;
							}
						} catch (e) {
							r = xhr.responseText;
						}
						frappe.request.cleanup({}, r);

						file.doc = file_doc;
						if (props.on_success) {
							props.on_success(file_doc, r);
						}
						if (
							(i == files.value.length - 1 &&
								files.value.every((f) => f.request_succeeded)) ||
							(show_web_link.value && file.file_url)
						) {
							close_dialog.value = true;
						}
					}
				} else if (xhr.status === 403) {
					reject();
					file.failed = true;
					let response = parse_error_response(xhr.responseText);
					file.error_message = response.error_message
						? __("Not permitted. {0}.", [response.error_message])
						: __("Not permitted");
					if (response.server_messages.length) {
						file.error_message += `\n${response.server_messages.join("\n")}`;
					}
					show_upload_error(file);
				} else if (xhr.status === 413) {
					reject();
					file.failed = true;
					file.error_message = __("Size exceeds the maximum allowed file size.");
				} else if (xhr.status === 417) {
					reject();
					// regular frappe.throw() in backend
					file.failed = true;
					let response = parse_error_response(xhr.responseText);
					file.error_message = response.server_messages.length
						? response.server_messages.join("\n")
						: __("File upload failed.");
					show_upload_error(file);
				} else {
					reject();
					file.failed = true;
					let detail =
						xhr.statusText ||
						__("Server error during upload. The file might be corrupted.");
					file.error_message =
						xhr.status === 0
							? __("XMLHttpRequest Error")
							: `${xhr.status} : ${detail}`;

					let error = null;
					try {
						error = JSON.parse(xhr.responseText);
					} catch (e) {
						// pass
					}
					frappe.request.cleanup({}, error);
				}
			};

			xhr.open("POST", "/api/method/upload_file", true);
			xhr.setRequestHeader("Accept", "application/json");
			xhr.setRequestHeader("X-Frappe-CSRF-Token", frappe.csrf_token);

			let form_data = new FormData();
			if (chunk_blob) {
				form_data.append("file", chunk_blob, file.name);
			}

			form_data.append("is_private", +file.private);
			form_data.append("folder", props.folder);
			form_data.append("total_file_size", file.file_obj?.size ?? 0);

			if (use_chunks) {
				form_data.append("chunk_index", chunk_index);
				form_data.append("total_chunk_count", total_chunks);
				form_data.append("chunk_byte_offset", chunk_byte_offset);
			}

			if (file.file_url) form_data.append("file_url", file.file_url);
			if (file.file_size) form_data.append("file_size", file.file_size);
			if (file.file_name) form_data.append("file_name", file.file_name);
			if (file.library_file_name)
				form_data.append("library_file_name", file.library_file_name);
			if (props.doctype) form_data.append("doctype", props.doctype);
			if (props.docname) form_data.append("docname", props.docname);
			if (props.fieldname) form_data.append("fieldname", props.fieldname);
			if (props.field_doctype) form_data.append("field_doctype", props.field_doctype);
			if (props.method) form_data.append("method", props.method);
			if (file.optimize) form_data.append("optimize", true);
			if (props.attach_doc_image) {
				form_data.append("max_width", 200);
				form_data.append("max_height", 200);
			}

			xhr.send(form_data);
		});
	};

	// Slice and send chunks sequentially
	let chunk_byte_offset = 0;
	for (let chunk_index = 0; chunk_index < total_chunks; chunk_index++) {
		const chunk_blob = file.file_obj
			? file.file_obj.slice(chunk_byte_offset, chunk_byte_offset + CHUNK_SIZE)
			: null;
		await send_chunk(chunk_blob, chunk_index, chunk_byte_offset);
		chunk_byte_offset += CHUNK_SIZE;
	}
}

function show_upload_error(file) {
	if (show_web_link.value && web_link.value && file.file_url) {
		web_link.value.invalid_input(file.error_message);
	} else if (!files.value.includes(file)) {
		frappe.msgprint({
			title: __("Upload Failed"),
			message: file.error_message,
			indicator: "red",
		});
	}
}

function parse_error_response(response_text) {
	let error_message = "";
	let server_messages = [];

	try {
		let response = JSON.parse(response_text);
		error_message = response._error_message || "";

		try {
			server_messages.push(
				...JSON.parse(response._server_messages || "[]").map((m) => {
					let parsed = JSON.parse(m);
					return parsed.message;
				})
			);
		} catch (e) {
			console.warn("Failed to parse server message", e);
		}
	} catch (e) {
		console.warn("Failed to parse error response", e);
	}

	return {
		error_message,
		server_messages,
	};
}
function capture_image() {
	const capture = new frappe.ui.Capture({
		animate: false,
		error: true,
	});
	capture.show();
	capture.submit((data_urls) => {
		data_urls.forEach((data_url) => {
			let filename = `capture_${frappe.datetime
				.now_datetime()
				.replaceAll(/[: -]/g, "_")}.png`;
			url_to_file(data_url, filename, "image/png").then((file) => add_files([file]));
		});
	});
}
function show_google_drive_picker() {
	close_dialog.value = true;
	props.before_other_picker?.();
	let google_drive = new GoogleDrivePicker({
		pickerCallback: (data) => google_drive_callback(data),
		...google_drive_settings.value,
	});
	google_drive.loadPicker();
}
function google_drive_callback(data) {
	if (data.action == google.picker.Action.PICKED) {
		upload_file({
			file_url: data.docs[0].url,
			file_name: data.docs[0].name,
		});
	} else if (data.action == google.picker.Action.CANCEL) {
		cur_frm.attachments.new_attachment();
	}
}
function url_to_file(url, filename, mime_type) {
	return fetch(url)
		.then((res) => res.arrayBuffer())
		.then((buffer) => new File([buffer], filename, { type: mime_type }));
}

// computed
let pending_files = computed(() => files.value.filter((file) => !file.request_succeeded));
let can_upload = computed(
	() =>
		props.show_upload_button &&
		currently_uploading.value === -1 &&
		!show_image_cropper.value &&
		(files.value.length > 0 || show_file_browser.value || show_web_link.value)
);
let upload_complete = computed(() => {
	return (
		files.value.length > 0 &&
		files.value.every((file) => file.total !== 0 && file.progress === file.total)
	);
});
let private_hint = computed(() => {
	return props.force_private
		? __("Files attached to {0} must be private", [__(props.doctype)])
		: null;
});

// watcher
watch(
	files,
	(newvalue, oldvalue) => {
		if (!props.allow_multiple && newvalue.length > 1) {
			files.value = [newvalue[newvalue.length - 1]];
		}
	},
	{ deep: true }
);

defineExpose({
	files,
	add_files,
	upload_file,
	upload_files,
	toggle_all_private,
	wrapper_ready,
	close_dialog,
	hide_dialog_footer,
});
</script>

<style scoped>
.file-upload-area {
	min-height: 16rem;
	display: flex;
	align-items: center;
	justify-content: center;
	border: 1px dashed var(--dark-border-color);
	border-radius: var(--radius);
	cursor: pointer;
	background-color: var(--bg-color);
}

.btn-file-upload {
	padding: calc(var(--spacing) * 1) calc(var(--spacing) * 2);
	border: none;
	border-radius: var(--radius);
	background-color: transparent;
	color: var(--text-muted);
	font-size: var(--text-xs);
	line-height: 1.5;
	cursor: pointer;
}
</style>

<style>
.file-uploader-dialog .modal-dialog {
	max-width: 575px;
}
</style>
