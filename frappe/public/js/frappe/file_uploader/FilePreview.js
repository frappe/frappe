import makeProgressRing from "./ProgressRing.js";

export default function makeFilePreview(Vue) {
	const { h, ref, onMounted, computed } = Vue;
	const ProgressRing = makeProgressRing(Vue);
	return {
		props: {
			file: Object,
			allow_toggle_private: {
				default: true,
			},
			show_private_checkbox: {
				default: true,
			},
			private_hint: {
				default: null,
			},
			allow_toggle_optimize: {
				default: true,
			},
		},
		emits: ["toggle_optimize", "toggle_private", "toggle_image_cropper", "remove"],
		setup(props, { emit }) {
			// variables
			let src = ref(null);

			// computed
			let file_size = computed(() => {
				return frappe.form.formatters.FileSize(props.file.file_obj.size);
			});

			let uploaded = computed(() => {
				return props.file.request_succeeded;
			});
			let is_image = computed(() => {
				return props.file.file_obj.type.startsWith("image");
			});
			let is_pdf = computed(() => {
				return props.file.file_obj.type == "application/pdf";
			});
			let allow_toggle_optimize = computed(() => {
				let is_svg = props.file.file_obj.type == "image/svg+xml";
				return (
					props.allow_toggle_optimize &&
					((is_image.value && !is_svg) || is_pdf.value) &&
					!uploaded.value &&
					!props.file.failed
				);
			});

			let show_private_checkbox = computed(() => {
				return !uploaded.value && !props.file.failed;
			});

			let is_cropable = computed(() => {
				let croppable_types = ["image/jpeg", "image/png"];
				return (
					!uploaded.value &&
					!props.file.uploading &&
					!props.file.failed &&
					croppable_types.includes(props.file.file_obj.type)
				);
			});
			let progress = computed(() => {
				let value = Math.round((props.file.progress * 100) / props.file.total);
				if (isNaN(value)) {
					value = 0;
				}
				return value;
			});

			// mounted
			onMounted(() => {
				if (is_image.value) {
					if (window.FileReader) {
						let fr = new FileReader();
						fr.onload = () => (src.value = fr.result);
						fr.readAsDataURL(props.file.file_obj);
					}
				}
			});
			function checkbox(id, label, checked, event, disabled = false) {
				return h("label", { id, class: "frappe-checkbox" }, [
					h("input", {
						type: "checkbox",
						checked,
						disabled,
						onChange: () => emit(event),
					}),
					label,
				]);
			}
			function actions(file) {
				return h("div", { class: "file-actions" }, [
					file.uploading &&
						!uploaded.value &&
						!file.failed &&
						h(ProgressRing, {
							primary: "var(--primary-color)",
							secondary: "var(--gray-200)",
							radius: 24,
							progress: progress.value,
							stroke: 3,
						}),
					uploaded.value &&
						h("div", { innerHTML: frappe.utils.icon("circle-check", "lg") }),
					file.failed && h("div", { innerHTML: frappe.utils.icon("circle-x", "lg") }),
					h("div", { class: "file-action-buttons" }, [
						is_cropable.value &&
							h("button", {
								class: "btn btn-crop muted",
								onClick: () => emit("toggle_image_cropper"),
								innerHTML: frappe.utils.icon("crop", "md"),
								title: __("Crop"),
							}),
						!uploaded.value &&
							!file.uploading &&
							!file.failed &&
							h("button", {
								class: "btn muted",
								onClick: () => emit("remove"),
								innerHTML: frappe.utils.icon("x", "md"),
								title: __("Remove"),
							}),
					]),
				]);
			}
			function warning(file) {
				if (file.error_message)
					return h("div", {
						class: "mt-2 whitespace-pre-wrap",
						innerHTML: frappe.ui.alert.html({
							title: frappe.utils.html2text(file.error_message),
							theme: "red",
						}),
					});
				if (!file.private && !uploaded.value && !file.failed)
					return h("div", {
						innerHTML: frappe.ui.alert.html({
							title: __(
								"This file is public and can be accessed by anyone, even without logging in. Mark it private to limit access."
							),
							theme: "yellow",
						}),
					});
			}
			return () => {
				const { file, private_hint, allow_toggle_private } = props;
				const filename = h("span", { class: "file-name" }, file.name);
				return h("div", { class: "file-preview-outline" }, [
					h("div", { class: "file-preview" }, [
						h("div", { class: "file-icon" }, [
							is_image.value
								? h("img", { src: src.value, alt: file.name })
								: h("div", {
										class: "fallback",
										innerHTML: frappe.utils.icon("file", "md"),
								  }),
						]),
						h("div", [
							h("div", [
								file.doc
									? h(
											"a",
											{
												class: "flex",
												href: file.doc.file_url,
												target: "_blank",
											},
											[filename]
									  )
									: filename,
							]),
							h("div", [h("span", { class: "file-size" }, file_size.value)]),
							h("div", { class: "flex config-area" }, [
								allow_toggle_optimize.value &&
									checkbox(
										"uploader-optimize-checkbox",
										__("Optimize"),
										file.optimize,
										"toggle_optimize"
									),
								show_private_checkbox.value &&
									checkbox(
										"uploader-private-checkbox",
										__("Private"),
										file.private,
										"toggle_private",
										!allow_toggle_private
									),
							]),
							show_private_checkbox.value &&
								private_hint &&
								h("div", { class: "private-hint" }, private_hint),
						]),
						actions(file),
					]),
					h("div", { class: "w-100" }, [warning(file)]),
				]);
			};
		},
	};
}
