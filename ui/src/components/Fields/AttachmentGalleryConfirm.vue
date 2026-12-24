<!-- Deleting an attachment asks first: a Dialog on a computer, a BottomSheet on a phone. -->
<template>
	<BottomSheet v-if="isPhone" v-model:open="open" :title="title">
		<div class="flex flex-col gap-2 px-4 pb-8" data-gallery-confirm>
			<Button
				size="lg"
				variant="solid"
				theme="red"
				:label="__('Delete')"
				:loading="deleting"
				@click="confirm"
			/>
			<Button
				size="lg"
				:label="__('Cancel', [], 'Secondary button in warning dialog')"
				@click="open = false"
			/>
		</div>
	</BottomSheet>
	<Dialog
		v-else
		v-model:open="open"
		size="sm"
		:title="title"
		:actions="[
			{
				label: __('Cancel', [], 'Secondary button in warning dialog'),
				onClick: ({ close }) => close(),
			},
			{ label: __('Delete'), variant: 'solid', theme: 'red', onClick: confirm },
		]"
	/>
</template>

<script setup lang="ts">
import { computed, ref } from "vue";
import { BottomSheet, Button, Dialog } from "frappe-ui";
import { usePhone } from "../../composables/usePhone";
import { translate as __ } from "../../utils/translate";

// A prop, not an emit, so both shells can wait for the delete to end.
const props = defineProps<{ fileName: string; onConfirm: () => Promise<void> }>();

const open = defineModel<boolean>("open", { default: false });

const isPhone = usePhone();
const deleting = ref(false);
const title = computed(() => __("Delete {0}?", [props.fileName]));

async function confirm() {
	if (deleting.value) return;
	deleting.value = true;
	try {
		await props.onConfirm();
		open.value = false;
	} finally {
		deleting.value = false;
	}
}
</script>
