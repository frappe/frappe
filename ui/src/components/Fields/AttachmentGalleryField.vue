<!-- The Attachment Gallery fieldtype. It holds no value: it shows the files attached to the record,
     narrowed by the field's link filters and sorted by name, as desk's control does. An image opens
     the viewer, any other file a new tab; Add uploads files onto the record and Delete asks first.
     A side panel row is one line, a few thumbnails and the count, and opens the gallery in a Dialog
     (a BottomSheet on a phone). -->
<template>
	<div>
		<!-- A native button as AttachField's panel row: the row is one click target, not a frappe-ui control. -->
		<button
			v-if="panel"
			type="button"
			data-slot="control"
			class="flex h-7 w-full min-w-0 items-center gap-2 px-2 text-start text-base focus:outline-none disabled:cursor-default"
			:disabled="isUnsaved || (!editable && !attachments.length)"
			:aria-label="field.label"
			:aria-invalid="error?.length ? true : undefined"
			:aria-describedby="error?.length ? errorId : undefined"
			@click="onPanelClick"
		>
			<Skeleton v-if="!isUnsaved && isFirstLoad" class="h-4 w-20 rounded-2" />
			<template v-else-if="!isUnsaved && attachments.length">
				<span v-if="thumbnails.length" class="flex shrink-0">
					<img
						v-for="(image, position) in thumbnails"
						:key="image.name"
						:src="image.url"
						alt=""
						loading="lazy"
						class="size-5 rounded-2 bg-surface-gray-2 object-cover"
						:class="position ? '-ms-1.5 ring-2 ring-surface-base' : ''"
					/>
				</span>
				<span class="truncate text-ink-gray-8">{{ countLabel }}</span>
			</template>
			<template v-else>
				<span
					v-if="!isUnsaved && editable && !loadError"
					class="lucide-paperclip size-3.5 shrink-0 text-ink-gray-4"
					aria-hidden="true"
				/>
				<span class="truncate text-ink-gray-4">{{ panelPlaceholder }}</span>
			</template>
		</button>
		<div v-else role="group" :aria-labelledby="field.label ? labelId : undefined">
			<InputLabel
				v-if="field.label"
				:id="labelId"
				:label="field.label"
				:required="field.reqd"
				class="mb-1.5 text-p-sm-medium text-ink-gray-7"
			/>
			<div
				v-if="message"
				class="flex h-7 items-center rounded-4 bg-surface-gray-2 px-2 text-base text-ink-gray-4"
				data-slot="message"
			>
				<span class="truncate">{{ message }}</span>
			</div>
			<AttachmentGalleryGrid
				v-else
				:attachments="attachments"
				:editable="editable"
				:loading="isFirstLoad"
				:busy="busy"
				@open="openAttachment"
				@remove="askRemove"
				@add="openUpload"
			/>
			<ErrorMessage v-if="error?.length" :message="error" class="mt-1.5" />
			<InputDescription
				v-else-if="field.description"
				:id="descriptionId"
				:description="field.description"
				class="mt-1.5"
			>
				<FieldDescription :html="field.description" />
			</InputDescription>
		</div>

		<component
			:is="isPhone ? BottomSheet : Dialog"
			v-if="panel && galleryMounted"
			v-model:open="galleryOpen"
			:title="field.label || __('Attachments')"
		>
			<div :class="isPhone ? 'px-4 pb-8' : ''" data-gallery-dialog>
				<AttachmentGalleryGrid
					:attachments="attachments"
					:editable="editable"
					:loading="isFirstLoad"
					:busy="busy"
					@open="openAttachment"
					@remove="askRemove"
					@add="openUpload"
				/>
			</div>
		</component>
		<AttachmentGalleryViewer
			v-if="viewerMounted"
			v-model:index="viewerIndex"
			:images="images"
			:editable="editable"
			@remove="askRemove"
		/>
		<AttachmentGalleryConfirm
			v-if="removing"
			v-model:open="confirmOpen"
			:fileName="removing.file_name"
			:onConfirm="remove"
		/>
		<FileUploadDialog
			v-if="uploadMounted"
			v-model:open="uploadOpen"
			:title="__('Attach files')"
			:multiple="true"
			:attachTo="attachTo"
			:transport="transport"
			:restrictions="restrictions"
			progressMode="field"
			@uploading="onUploading"
			@committed="onCommitted"
		/>
	</div>
</template>

<script setup lang="ts">
import { computed, defineAsyncComponent, inject, ref, useId, watch } from "vue";
import { BottomSheet, Dialog, ErrorMessage, Skeleton, toast } from "frappe-ui";
import { InputDescription, InputLabel } from "frappe-ui/experimental";
import type { Restrictions, UploadResult, UploadTransport } from "../FileUpload/types";
import { usePhone } from "../../composables/usePhone";
import { translate as __ } from "../../utils/translate";
import AttachmentGalleryGrid from "./AttachmentGalleryGrid.vue";
import FieldDescription from "./FieldDescription.vue";
import { DocKey } from "./types";
import type { FieldComponentProps } from "./types";
import { attachmentFilters, useRecordAttachments } from "./useRecordAttachments";
import type { RecordAttachment } from "./useRecordAttachments";

const FileUploadDialog = defineAsyncComponent(() => import("../FileUpload/FileUploadDialog.vue"));
const AttachmentGalleryViewer = defineAsyncComponent(
	() => import("./AttachmentGalleryViewer.vue")
);
const AttachmentGalleryConfirm = defineAsyncComponent(
	() => import("./AttachmentGalleryConfirm.vue")
);

// `transport` / `restrictions` come from the node's `ui.props`, as AttachField's do.
const props = defineProps<
	FieldComponentProps & { transport?: UploadTransport; restrictions?: Restrictions }
>();

const doc = inject(DocKey, ref<Record<string, any>>({}));
const isPhone = usePhone();
const labelId = useId();
const descriptionId = useId();

const doctype = computed<string | undefined>(() => doc.value?.doctype ?? props.record?.doctype);
const name = computed<string | undefined>(() => doc.value?.name ?? props.record?.name);
const isUnsaved = computed(() => Boolean(doc.value?.__islocal) || !doctype.value || !name.value);
const editable = computed(() => !props.field.readOnly);

const {
	attachments,
	isFirstLoad,
	error: loadError,
	reload,
	remove: removeFile,
} = useRecordAttachments({
	doctype: () => (isUnsaved.value ? undefined : doctype.value),
	name,
	fieldname: () => props.field.fieldname,
	filters: () => attachmentFilters(props.field, doc.value ?? {}),
	modified: () => doc.value?.modified,
});

const images = computed(() => attachments.value.filter((attachment) => attachment.is_image));
const thumbnails = computed(() => images.value.slice(0, 3));
const countLabel = computed(() =>
	attachments.value.length === 1 ? __("1 file") : __("{0} files", [attachments.value.length])
);

// What shows in place of the tiles: desk's words.
const message = computed(() => {
	if (isUnsaved.value) return __("Save the record to attach files.");
	if (loadError.value) return __("Unable to load attachments.");
	if (!editable.value && !isFirstLoad.value && !attachments.value.length)
		return __("No attachments");
	return null;
});

const panelPlaceholder = computed(() => {
	if (isUnsaved.value) return __("Save the record to attach files");
	if (loadError.value) return __("Unable to load attachments");
	return editable.value ? __("Add files") : "—";
});

// ── panel row ────────────────────────────────────────────────────────────────

const galleryMounted = ref(false);
const galleryOpen = ref(false);

// An empty row has nothing to show yet, so its click goes straight to the uploader.
function onPanelClick() {
	if (!attachments.value.length) return openUpload();
	galleryMounted.value = true;
	galleryOpen.value = true;
}

// ── viewer ───────────────────────────────────────────────────────────────────

const viewerMounted = ref(false);
const viewerIndex = ref<number | null>(null);

function openAttachment(attachment: RecordAttachment) {
	viewerMounted.value = true;
	viewerIndex.value = images.value.indexOf(attachment);
}

// ── delete ───────────────────────────────────────────────────────────────────

const removing = ref<RecordAttachment | null>(null);
const confirmOpen = ref(false);

function askRemove(attachment: RecordAttachment) {
	if (!editable.value) return;
	removing.value = attachment;
	confirmOpen.value = true;
}

async function remove() {
	const attachment = removing.value;
	if (!attachment) return;
	try {
		await removeFile(attachment);
	} catch {
		toast.error(__("Could not delete {0}", [attachment.file_name]));
	}
}

// ── upload ───────────────────────────────────────────────────────────────────

// Kept apart as AttachField's are: the dialog stays mounted while its commit runs.
const uploadMounted = ref(false);
const uploadOpen = ref(false);
const busy = ref(false);

const attachTo = computed(() => ({
	doctype: doctype.value!,
	docname: name.value!,
	fieldname: props.field.fieldname,
}));

function openUpload() {
	if (!editable.value || isUnsaved.value) return;
	uploadMounted.value = true;
	uploadOpen.value = true;
}

function onUploading(value: boolean) {
	busy.value = value;
	if (!value && !uploadOpen.value) uploadMounted.value = false;
}

function onCommitted(results: UploadResult[]) {
	if (results.length) void reload();
}

watch(uploadOpen, (open) => {
	if (!open && !busy.value) uploadMounted.value = false;
});
</script>
