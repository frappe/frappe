<template>
	<div class="pfb-insp-body">
		<!-- Based on toggle + letter head actions -->
		<div class="pfb-insp-section">
			<div class="pfb-insp-section-body" style="padding-top: 10px">
				<SegmentedRow
					v-if="letterhead"
					:label="__('Based on')"
					:model-value="zone_source"
					:options="[
						{ value: 'Image', label: __('Image') },
						{ value: 'HTML', label: __('HTML') },
					]"
					@update:model-value="set_source"
				/>
				<div v-if="letterhead" class="pfb-insp-hint text-muted">
					{{
						__(
							"Letter head changes are saved right away and apply to every print format that uses it."
						)
					}}
				</div>
			</div>
		</div>

		<!-- HTML section -->
		<InspectorSection v-if="letterhead && zone_source === 'HTML'" :label="__('HTML')">
			<div
				class="pfb-html-preview"
				v-if="letterhead[html_content_field]"
				v-html="letterhead[html_content_field]"
			></div>
			<div v-else class="pfb-insp-hint text-muted">
				{{ __("No HTML content yet.") }}
			</div>
			<button class="es-button" data-size="xs" @click="edit_html">
				<span v-html="frappe.utils.icon('pencil', 'xs')"></span>
				{{ __("Edit HTML") }}
			</button>
		</InspectorSection>

		<!-- Image section -->
		<InspectorSection v-if="letterhead && zone_source === 'Image'" :label="__('Image')">
			<!-- Alignment -->
			<SegmentedRow
				:label="__('Align')"
				:model-value="zone_align"
				:options="
					['Left', 'Center', 'Right'].map((d) => ({
						value: d,
						label: __(d),
					}))
				"
				@update:model-value="set_align"
			/>
			<SliderRow
				v-if="letterhead[image_field]"
				:label="__('Size')"
				:max="zone_size_max"
				:model-value="zone_size"
				@update:model-value="set_size"
			/>
			<!-- Image source -->
			<ImageUploadControl
				:model-value="letterhead[image_field] || ''"
				@update:model-value="set_image"
			/>
		</InspectorSection>

		<InspectorSection v-if="letterhead" :label="__('Pages')">
			<ZoneShowOnRow :zone="zone" />
		</InspectorSection>
	</div>
</template>

<script setup>
import { computed, inject, onMounted, ref, watch } from "vue";
import { get_image_dimensions } from "../../utils";
import { zone_fields } from "../letterhead/zone_fields";
import { open_html_editor } from "../../composables/useHtmlEditorDialog";
import SegmentedRow from "./SegmentedRow.vue";
import SliderRow from "./SliderRow.vue";
import InspectorSection from "./InspectorSection.vue";
import ImageUploadControl from "./ImageUploadControl.vue";
import ZoneShowOnRow from "./ZoneShowOnRow.vue";

const props = defineProps({
	zone: { type: String, required: true },
});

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
	const lh = letterhead.value;
	if (!lh) return;
	const shown_source = zone_source.value;
	picked_source.value = val;
	const apply = () => {
		lh[source_field.value] = val;
		lh._dirty = true;
	};
	if (val === "Image" && lh[image_field.value]) {
		confirm_replace(apply, () => (picked_source.value = shown_source));
	} else {
		apply();
	}
}

function confirm_replace(replace, cancel) {
	const lh = letterhead.value;
	const content = lh[html_content_field.value];
	if (!content?.trim() || is_generated_image_markup(content, lh[image_field.value])) {
		replace();
		return;
	}
	const name = frappe.utils.bold(lh.name);
	frappe.confirm(
		props.zone === "header"
			? __(
					"Replace the header of {0} with the picture? Its current content will be removed. Other print formats that use this letter head will change too.",
					[name]
			  )
			: __(
					"Replace the footer of {0} with the picture? Its current content will be removed. Other print formats that use this letter head will change too.",
					[name]
			  ),
		replace,
		cancel,
		__("Replace"),
		__("Cancel")
	);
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
		letterhead.value[other] = is_width ? v / aspect_ratio.value : aspect_ratio.value * v;
	}
	letterhead.value._dirty = true;
}

function is_generated_image_markup(content, image) {
	const body = new DOMParser().parseFromString(content, "text/html").body;
	const wrapper = body.children.length === 1 ? body.firstElementChild : null;
	const img = wrapper?.children.length === 1 ? wrapper.firstElementChild : null;
	return img?.tagName === "IMG" && img.getAttribute("src") === image && !body.textContent.trim();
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
	const lh = letterhead.value;
	get_image_dimensions(url)
		.then((dimensions) => {
			if (lh === letterhead.value) confirm_replace(() => use_image(lh, url, dimensions));
		})
		.catch(() => {
			frappe.show_alert({ message: __("Could not load this image"), indicator: "orange" });
		});
}

function use_image(lh, url, { width, height }) {
	aspect_ratio.value = width / height;
	range_field.value = aspect_ratio.value > 1 ? width_field.value : height_field.value;
	let new_width = width > 200 ? 200 : width;
	let new_height = new_width / aspect_ratio.value;
	if (new_height > 80) {
		new_height = 80;
		new_width = aspect_ratio.value * new_height;
	}
	lh[image_field.value] = url;
	lh[width_field.value] = new_width;
	lh[height_field.value] = new_height;
	if (props.zone === "footer" && zone_source.value === "Image") {
		lh[source_field.value] = "Image";
	}
	lh._dirty = true;
}

function edit_html() {
	open_html_editor({
		title:
			props.zone === "header" ? __("Edit Letter Head HTML") : __("Edit Letter Head Footer"),
		initial_html: letterhead.value?.[html_content_field.value] || "",
		doctype: store.meta.value?.name,
		docname: store.preview_doc_name.value,
		css_hint: __("Put CSS in the Custom CSS field of the letter head."),
		on_save: (html) => {
			letterhead.value[html_content_field.value] = html;
			letterhead.value[source_field.value] = "HTML";
			letterhead.value._dirty = true;
		},
	});
}
</script>
