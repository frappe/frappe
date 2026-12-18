import { h } from "vue";
import ImageUploadControl from "./ImageUploadControl.js";
import SizeRow from "./SizeRow.js";
import { get_image_dimensions } from "../../utils.js";
import { useSelectedField } from "./useSelectedField.js";

export default {
	name: "ImageBlockRows",
	setup() {
		const { selected_field } = useSelectedField();

		function set_image_url(url) {
			selected_field.value.image_url = url;
			if (!url) {
				selected_field.value.width = "";
				return;
			}
			get_image_dimensions(url)
				.then(({ width }) => {
					if (!parseFloat(selected_field.value.width)) {
						selected_field.value.width = Math.min(width, 300) + "px";
					}
				})
				.catch(() => {});
		}
		return () => [
			h(ImageUploadControl, {
				modelValue: selected_field.value.image_url,
				"onUpdate:modelValue": set_image_url,
			}),
			selected_field.value.image_url
				? h(SizeRow, {
						label: __("Size"),
						modelValue: selected_field.value.width,
						"onUpdate:modelValue": (v) => (selected_field.value.width = v),
				  })
				: null,
		];
	},
};
