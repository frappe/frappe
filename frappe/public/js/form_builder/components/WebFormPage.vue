<!-- The builder canvas of a Web Form: the page's banner, title and description above its fields -->
<script setup>
import { computed, onMounted, ref, toRaw, watch } from "vue";
import { useStore } from "../store";

const store = useStore();
const header = computed(() => store.page_header);

let title_input = ref(null);
let description_wrapper = ref(null);
let description_control = null;
// set_value runs change, so a loaded value would come back as an edit
let loading_description = false;

const banner_icon = frappe.utils.icon("image-plus", "sm");

const can_create_doc_type = frappe.model.can_create("DocType");
const has_fields = computed(() =>
	(store.form.layout.tabs || []).some((tab) =>
		tab.sections.some((section) => section.columns.some((column) => column.fields.length))
	)
);
// picking a DocType replaces the fields, so it is offered only before the first one
const offer_doc_type = computed(
	() => !store.read_only && !header.value.doc_type && !has_fields.value
);

// the form code matches the builder by frm identity, which the store's proxy breaks
function use_existing_doc_type() {
	toRaw(store.frm).trigger("use_existing_doc_type");
}

function set_title(event) {
	store.set_page_header_value("title", event.target.value);
}

// web_form.js deletes the File after the next save unless the doc still uses it
function clear_banner_on_save() {
	const frm = toRaw(store.frm);
	if (frm.is_new() || !header.value.banner_image) return;
	frm.cleared_banners ??= {};
	(frm.cleared_banners[frm.docname] ??= []).push(header.value.banner_image);
}

function attach_banner() {
	clear_banner_on_save();
	store.frm.fields_dict.banner_image.on_attach_doc_image();
}

function remove_banner() {
	frappe.confirm(__("Are you sure you want to delete the attachment?"), () => {
		clear_banner_on_save();
		store.set_page_header_value("banner_image", "");
	});
}

function make_description_control() {
	description_control = frappe.ui.form.make_control({
		parent: description_wrapper.value,
		df: {
			fieldtype: "Text Editor",
			fieldname: "introduction_text",
			placeholder: __("Add a description"),
			read_only: store.read_only,
			theme: "bubble",
			get_toolbar_options: () => [
				["bold", "italic", "link"],
				[{ list: "ordered" }, { list: "bullet" }],
				["clean"],
			],
			change: () => {
				if (loading_description) return;
				let value = description_control.get_value() || "";
				if (value !== header.value.introduction_text) {
					store.set_page_header_value("introduction_text", value);
				}
			},
		},
		render_input: true,
		only_input: true,
	});
	load_description(header.value.introduction_text);
}

function load_description(value) {
	loading_description = true;
	description_control.set_value(value).finally(() => (loading_description = false));
}

// an edit made outside the builder lands here through sync_page_header
watch(
	() => header.value.introduction_text,
	(value) => {
		if (description_control && value !== (description_control.get_value() || "")) {
			load_description(value);
		}
	}
);

// the canvas outlives a switch to another Web Form, and Quill reads readOnly only once
watch(
	() => store.read_only,
	(read_only) => {
		if (!description_control) return;
		description_control.df.read_only = read_only;
		description_control.quill?.enable(!read_only);
	}
);

onMounted(() => {
	make_description_control();
	if (store.frm.is_new() && !header.value.title) title_input.value?.focus();
});
</script>

<template>
	<div class="web-form-card">
		<div v-if="header.banner_image" class="banner h-30">
			<img :src="header.banner_image" :alt="__('Banner Image')" />
			<div v-if="!store.read_only" class="banner-actions">
				<button type="button" class="es-button" data-size="xs" @click="attach_banner">
					{{ __("Change") }}
				</button>
				<button type="button" class="es-button" data-size="xs" @click="remove_banner">
					{{ __("Remove") }}
				</button>
			</div>
		</div>

		<div class="page-header">
			<button
				v-if="!header.banner_image && !store.read_only"
				class="add-banner"
				@click="attach_banner"
			>
				<span v-html="banner_icon" />
				{{ __("Add banner image") }}
			</button>

			<input
				ref="title_input"
				class="title-input"
				:value="header.title"
				:placeholder="__('Untitled form')"
				:disabled="store.read_only"
				@input="set_title"
			/>

			<div ref="description_wrapper" class="description" />
		</div>

		<slot v-if="can_create_doc_type || header.doc_type" />

		<div v-if="offer_doc_type" class="use-doc-type">
			<template v-if="can_create_doc_type">{{ __("or") }}</template>
			<button class="use-doc-type-link" @click="use_existing_doc_type">
				{{
					can_create_doc_type
						? __("use an existing DocType")
						: __("Select a DocType to start")
				}}
			</button>
		</div>
	</div>
</template>

<style lang="scss" scoped>
.web-form-card {
	max-width: 800px;
	margin: var(--margin-lg) auto;
	border: 1px solid var(--dark-border-color);
	border-radius: var(--radius-md);
	background-color: var(--fg-color);
	overflow: hidden;
}

.banner {
	position: relative;

	img {
		width: 100%;
		height: 100%;
		object-fit: cover;
	}

	.banner-actions {
		position: absolute;
		top: var(--padding-sm);
		right: var(--padding-sm);
		display: none;
		gap: var(--margin-xs);
	}

	&:hover .banner-actions,
	&:focus-within .banner-actions {
		display: flex;
	}
}

.page-header {
	padding: var(--web-form-padding) var(--web-form-padding) var(--padding-md);
}

.banner + .page-header {
	padding-top: 1.5rem;
}

// lines the page tabs up with the title; each tab pads its label by 15px
:deep(.tab-header) {
	padding-left: calc(var(--web-form-padding) - var(--padding-md));
}

// keeps its space, so the title doesn't jump when it shows
.add-banner {
	display: inline-flex;
	align-items: center;
	gap: var(--margin-xs);
	margin-bottom: var(--margin-xs);
	border: none;
	background: transparent;
	padding: 0;
	font-size: var(--text-sm);
	color: var(--text-muted);
	opacity: 0;

	&:hover {
		color: var(--text-color);
	}
}

.web-form-card:hover .add-banner,
.add-banner:focus-visible {
	opacity: 1;
}

.title-input {
	width: 100%;
	border: none;
	background: transparent;
	padding: 0;
	font-size: var(--text-4xl);
	font-weight: var(--weight-semibold);
	color: var(--heading-color);

	&:focus {
		outline: none;
	}
}

// reads as plain text; the bubble toolbar shows on selection
.description {
	margin-top: var(--margin-sm);
	margin-left: calc(-1 * var(--padding-xs));

	:deep(.ql-editor:not(.read-mode)) {
		height: auto;
		min-height: 0;
		max-height: 200px;
		padding: var(--padding-xs);
		resize: none;
		color: var(--text-muted);
		background-color: transparent;
		border-radius: var(--border-radius);

		&:hover {
			background-color: var(--subtle-fg);
		}

		&:focus {
			color: var(--text-color);
			background-color: var(--control-bg);
		}
	}

	:deep(.ql-editor.ql-blank::before) {
		left: var(--padding-xs);
		right: var(--padding-xs);
	}
}

.use-doc-type {
	display: flex;
	justify-content: center;
	gap: var(--margin-xs);
	padding: 0 var(--web-form-padding) var(--web-form-padding);
	font-size: var(--text-sm);
	color: var(--text-muted);

	.use-doc-type-link {
		border: none;
		background: transparent;
		padding: 0;
		color: var(--text-color);
		text-decoration: underline;
	}
}
</style>
