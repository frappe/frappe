export default function makeImageCropper(Vue, Cropper) {
	const { h, computed, onMounted, ref, watch, onUnmounted } = Vue;
	return {
		props: {
			file: Object,
			fixed_aspect_ratio: Number,
		},
		emits: ["toggle_image_cropper"],
		setup(props, { emit }) {
			// variables
			let aspect_ratio = ref(
				props.fixed_aspect_ratio != null ? props.fixed_aspect_ratio : NaN
			);
			let src = ref(null);
			let cropper = ref(null);
			let image = ref(null);
			let image_ref = ref(null); // Template ref

			// methods
			function crop_image() {
				props.file.crop_box_data = cropper.value.getData();
				const canvas = cropper.value.getCroppedCanvas();
				const file_type = props.file.file_obj.type;
				canvas.toBlob((blob) => {
					var cropped_file_obj = new File([blob], props.file.name, {
						type: blob.type,
					});
					props.file.file_obj = cropped_file_obj;
					emit("toggle_image_cropper");
				}, file_type);
			}

			// mounted
			onMounted(() => {
				if (window.FileReader) {
					let fr = new FileReader();
					fr.onload = () => (src.value = fr.result);
					fr.readAsDataURL(props.file.cropper_file);
				}
				let crop_box = props.file.crop_box_data;
				image.value = image_ref.value;
				image.value.onload = () => {
					cropper.value = new Cropper(image.value, {
						zoomable: false,
						scalable: false,
						viewMode: 1,
						data: crop_box,
						aspectRatio: aspect_ratio.value,
					});
					window.cropper = cropper.value;
				};
			});

			//  computed
			let aspect_ratio_buttons = computed(() => {
				return [
					{
						label: __("1:1", null, "Image Cropper"),
						value: 1,
					},
					{
						label: __("4:3", null, "Image Cropper"),
						value: 4 / 3,
					},
					{
						label: __("16:9", null, "Image Cropper"),
						value: 16 / 9,
					},
					{
						label: __("Free", null, "Image Cropper"),
						value: NaN,
					},
				];
			});

			// watcher
			watch(
				aspect_ratio,
				(value) => {
					if (cropper.value) {
						cropper.value.setAspectRatio(value);
					}
				},
				{ deep: true }
			);
			onUnmounted(() => {
				image.value.onload = null;
				cropper.value?.destroy();
				if (window.cropper === cropper.value) delete window.cropper;
			});
			return () =>
				h("div", { class: "image-cropper" }, [
					h("div", [h("img", { ref: image_ref, src: src.value, alt: props.file.name })]),
					h("div", { class: "image-cropper-actions" }, [
						h("div", [
							props.fixed_aspect_ratio == null &&
								h(
									"div",
									{ class: "btn-group" },
									aspect_ratio_buttons.value.map(({ label, value }) =>
										h(
											"button",
											{
												type: "button",
												class: [
													"btn btn-default btn-sm",
													{
														active: Object.is(
															aspect_ratio.value,
															value
														),
													},
												],
												key: label,
												onClick: () => (aspect_ratio.value = value),
											},
											label
										)
									)
								),
						]),
						h("div", [
							props.fixed_aspect_ratio == null &&
								h(
									"button",
									{
										class: "btn btn-sm margin-right",
										onClick: () => emit("toggle_image_cropper"),
									},
									__("Back")
								),
							h(
								"button",
								{ class: "btn btn-primary btn-sm", onClick: crop_image },
								__("Crop")
							),
						]),
					]),
				]);
		},
	};
}
