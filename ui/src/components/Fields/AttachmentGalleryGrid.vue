<!-- The tiles of an Attachment Gallery: an image shows itself and opens the viewer, any other file
     its icon and name and opens in a new tab, and Add closes the row when the field is editable.
     72px tiles on a computer, three to a row on a phone. Delete sits on a tile's corner on hover and
     focus. A phone has no hover: an image deletes from the viewer, any other file keeps Delete showing. -->
<template>
	<div v-if="loading" :class="layout" aria-busy="true">
		<Skeleton v-for="index in 3" :key="index" :class="[tile, 'rounded-4']" />
	</div>
	<div v-else :class="layout">
		<div
			v-for="attachment in attachments"
			:key="attachment.name"
			class="group relative"
			:class="tile"
			data-slot="tile"
		>
			<!-- No frappe-ui atom is a picture tile; a native button keeps it focusable and Enter-able. -->
			<button
				v-if="attachment.is_image"
				type="button"
				data-slot="image"
				:title="attachment.file_name"
				:aria-label="attachment.file_name"
				:class="[surface, 'cursor-zoom-in hover:opacity-90']"
				@click="emit('open', attachment)"
			>
				<img
					:src="attachment.url"
					:alt="attachment.file_name"
					loading="lazy"
					class="size-full object-cover"
				/>
			</button>
			<a
				v-else
				:href="attachment.url"
				target="_blank"
				rel="noopener noreferrer"
				data-slot="file"
				:title="attachment.file_name"
				:class="[
					surface,
					'flex flex-col items-center justify-center gap-1.5 px-2 hover:bg-surface-gray-3',
				]"
			>
				<span class="lucide-file size-5 shrink-0 text-ink-gray-5" aria-hidden="true" />
				<span class="w-full truncate text-center text-sm text-ink-gray-7">
					{{ attachment.file_name }}
				</span>
			</a>
			<Button
				v-if="editable && (!isPhone || !attachment.is_image)"
				size="xs"
				variant="subtle"
				icon="lucide-trash-2"
				:label="__('Delete {0}', [attachment.file_name])"
				data-slot="delete"
				class="absolute end-1 top-1"
				:class="
					isPhone
						? null
						: 'opacity-0 focus-visible:opacity-100 group-focus-within:opacity-100 group-hover:opacity-100'
				"
				@click="emit('remove', attachment)"
			/>
		</div>
		<!-- A ghost tile: frappe-ui's Button has fixed heights and cannot be a square tile. -->
		<button
			v-if="editable"
			type="button"
			data-slot="add"
			:disabled="busy"
			:class="[
				tile,
				'flex flex-col items-center justify-center gap-1.5 rounded-4 text-sm text-ink-gray-6 hover:bg-surface-gray-3 focus:outline-none focus-visible:ring-2 focus-visible:ring-outline-gray-3 disabled:cursor-default',
			]"
			@click="emit('add')"
		>
			<span
				class="size-5"
				:class="busy ? 'lucide-loader-2 animate-spin' : 'lucide-plus'"
				aria-hidden="true"
			/>
			{{ busy ? __("Uploading") : __("Add") }}
		</button>
	</div>
</template>

<script setup lang="ts">
import { computed } from "vue";
import { Button, Skeleton } from "frappe-ui";
import { usePhone } from "../../composables/usePhone";
import { translate as __ } from "../../utils/translate";
import type { RecordAttachment } from "./useRecordAttachments";

defineProps<{
	attachments: RecordAttachment[];
	editable: boolean;
	/** The first load, with nothing cached: three placeholder tiles. */
	loading?: boolean;
	/** An upload is running. */
	busy?: boolean;
}>();

const emit = defineEmits<{
	open: [attachment: RecordAttachment];
	remove: [attachment: RecordAttachment];
	add: [];
}>();

const isPhone = usePhone();

const layout = computed(() => (isPhone.value ? "grid grid-cols-3 gap-2" : "flex flex-wrap gap-2"));
const tile = computed(() => (isPhone.value ? "aspect-square w-full" : "size-18"));
const surface =
	"block size-full overflow-hidden rounded-4 bg-surface-gray-2 focus:outline-none focus-visible:ring-2 focus-visible:ring-outline-gray-3";
</script>
