import { h, computed, inject, onMounted, ref, watch } from "vue";
import { get_image_dimensions } from "../../utils.js";
import { zone_fields } from "../letterhead/zone_fields.js";
import { open_html_editor } from "../../composables/useHtmlEditorDialog.js";
import SegmentedRow from "./SegmentedRow.js";
import SliderRow from "./SliderRow.js";
import InspectorSection from "./InspectorSection.js";
import ImageUploadControl from "./ImageUploadControl.js";
import ZoneShowOnRow from "./ZoneShowOnRow.js";

export default {
	name: "LetterHeadZoneInspector",
	props: {
		zone: { type: String, required: true },
	},
	setup(props) {
		const store = inject("$store");
		const { letterhead } = store;

		const F = computed(() => zone_fields(props.zone));
		const source_field = computed(() => F.value.source);
		const align_field = computed(() => F.value.align);
		const image_field = computed(() => F.value.image);
		const html_content_field = computed(() => F.value.content);
		const width_field = computed(() => F.value.width);
		const height_field = computed(() => F.value.height);

		const picked_source = ref(null);
		watch(letterhead, () => (picked_source.value = null));

		const zone_source = computed(() => {
			const lh = letterhead.value;
			if (!lh) return "Image";
			if (picked_source.value) return picked_source.value;
			if (lh[source_field.value] === "HTML") return "HTML";
			if (!lh[image_field.value] && lh[html_content_field.value]) return "HTML";
			return "Image";
		});
		const zone_align = computed(() => letterhead.value?.[align_field.value] ?? "Left");

		const aspect_ratio = ref(null);
		const range_field = ref(null);

		onMounted(() => {
			const img = letterhead.value?.[image_field.value];
			if (img) {
				get_image_dimensions(img)
					.then(({ width, height }) => {
						aspect_ratio.value = width / height;
						range_field.value =
							aspect_ratio.value > 1 ? width_field.value : height_field.value;
					})
					.catch(() => {});
			} else {
				range_field.value = width_field.value;
			}
		});

		const zone_size = computed(() => {
			const rf = range_field.value ?? width_field.value;
			return letterhead.value?.[rf] ?? (rf === width_field.value ? 200 : 80);
		});

		const zone_size_max = computed(() => {
			const rf = range_field.value ?? width_field.value;
			return rf === width_field.value ? 700 : 500;
		});

		function set_source(val) {
			if (!letterhead.value) return;
			picked_source.value = val;
			letterhead.value[source_field.value] = val;
			letterhead.value._dirty = true;
		}

		function set_align(val) {
			if (!letterhead.value) return;
			letterhead.value[align_field.value] = val;
			letterhead.value._dirty = true;
		}

		function set_size(val) {
			if (!letterhead.value || !range_field.value) return;
			const v = parseFloat(val);
			letterhead.value[range_field.value] = v;
			if (aspect_ratio.value) {
				const is_width = range_field.value === width_field.value;
				const other = is_width ? height_field.value : width_field.value;
				letterhead.value[other] = is_width
					? v / aspect_ratio.value
					: aspect_ratio.value * v;
			}
			letterhead.value._dirty = true;
		}

		function is_generated_image_markup(content, image) {
			const body = new DOMParser().parseFromString(content, "text/html").body;
			const wrapper = body.children.length === 1 ? body.firstElementChild : null;
			const img = wrapper?.children.length === 1 ? wrapper.firstElementChild : null;
			return (
				img?.tagName === "IMG" &&
				img.getAttribute("src") === image &&
				!body.textContent.trim()
			);
		}

		function set_image(url) {
			if (!letterhead.value) return;
			if (!url) {
				const old_image = letterhead.value[image_field.value];
				const content = letterhead.value[html_content_field.value] || "";
				letterhead.value[image_field.value] = "";
				if (old_image && is_generated_image_markup(content, old_image)) {
					letterhead.value[html_content_field.value] = "";
				}
				letterhead.value._dirty = true;
				return;
			}
			get_image_dimensions(url)
				.then(({ width, height }) => {
					aspect_ratio.value = width / height;
					range_field.value =
						aspect_ratio.value > 1 ? width_field.value : height_field.value;
					let new_width = width > 200 ? 200 : width;
					let new_height = new_width / aspect_ratio.value;
					if (new_height > 80) {
						new_height = 80;
						new_width = aspect_ratio.value * new_height;
					}
					letterhead.value[image_field.value] = url;
					letterhead.value[width_field.value] = new_width;
					letterhead.value[height_field.value] = new_height;
					if (props.zone === "footer" && zone_source.value === "Image") {
						letterhead.value[source_field.value] = "Image";
					}
					letterhead.value._dirty = true;
				})
				.catch(() => {
					frappe.show_alert({
						message: __("Could not load this image"),
						indicator: "orange",
					});
				});
		}

		function edit_html() {
			open_html_editor({
				title:
					props.zone === "header"
						? __("Edit Letter Head HTML")
						: __("Edit Letter Head Footer"),
				initial_html: letterhead.value?.[html_content_field.value] || "",
				doctype: store.meta.value?.name,
				docname: store.preview_doc_name.value,
				on_save: (html) => {
					letterhead.value[html_content_field.value] = html;
					letterhead.value[source_field.value] = "HTML";
					letterhead.value._dirty = true;
				},
			});
		}
		function source_settings() {
			return h("div", { class: "pfb-insp-section" }, [
				h(
					"div",
					{ class: "pfb-insp-section-body", style: { paddingTop: "10px" } },
					letterhead.value
						? [
								h(SegmentedRow, {
									label: __("Based on"),
									modelValue: zone_source.value,
									options: [
										{ value: "Image", label: __("Image") },
										{ value: "HTML", label: __("HTML") },
									],
									"onUpdate:modelValue": set_source,
								}),
								h(
									"div",
									{ class: "pfb-insp-hint text-muted" },
									__(
										"Letter head changes are saved right away and apply to every print format that uses it."
									)
								),
						  ]
						: []
				),
			]);
		}
		function html_settings() {
			const content = letterhead.value[html_content_field.value];
			return [
				content
					? h("div", { class: "pfb-html-preview", innerHTML: content })
					: h("div", { class: "pfb-insp-hint text-muted" }, __("No HTML content yet.")),
				h("button", { class: "es-button", "data-size": "xs", onClick: edit_html }, [
					h("span", { innerHTML: frappe.utils.icon("pencil", "xs") }),
					" " + __("Edit HTML"),
				]),
			];
		}
		function image_settings() {
			const image = letterhead.value[image_field.value];
			return [
				h(SegmentedRow, {
					label: __("Align"),
					modelValue: zone_align.value,
					options: ["Left", "Center", "Right"].map((d) => ({ value: d, label: __(d) })),
					"onUpdate:modelValue": set_align,
				}),
				image
					? h(SliderRow, {
							label: __("Size"),
							max: zone_size_max.value,
							modelValue: zone_size.value,
							"onUpdate:modelValue": set_size,
					  })
					: null,
				h(ImageUploadControl, {
					modelValue: image || "",
					"onUpdate:modelValue": set_image,
				}),
			];
		}
		return () =>
			h("div", { class: "pfb-insp-body" }, [
				source_settings(),
				letterhead.value && zone_source.value === "HTML"
					? h(InspectorSection, { key: "html", label: __("HTML") }, html_settings)
					: null,
				letterhead.value && zone_source.value === "Image"
					? h(InspectorSection, { key: "image", label: __("Image") }, image_settings)
					: null,
				letterhead.value
					? h(InspectorSection, { label: __("Pages") }, () =>
							h(ZoneShowOnRow, { zone: props.zone })
					  )
					: null,
			]);
	},
};
