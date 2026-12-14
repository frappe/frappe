<!-- Cancel Import asks first: a Dialog on a computer, a BottomSheet on a phone. -->
<template>
	<BottomSheet v-if="isPhone" v-model:open="open" :title="t('Confirm')">
		<div class="flex flex-col gap-5 px-4 pb-8">
			<p class="text-center text-p-base text-ink-gray-6">{{ message }}</p>
			<div class="flex flex-col gap-2">
				<Button
					size="lg"
					variant="solid"
					:label="t('Yes')"
					:loading="stopping"
					@click="confirm"
				/>
				<Button size="lg" :label="t('No')" @click="open = false" />
			</div>
		</div>
	</BottomSheet>
	<!-- The Dialog shows Yes as loading while confirm runs; both shells share the stopping guard. -->
	<Dialog
		v-else
		v-model:open="open"
		:title="t('Confirm')"
		:message="message"
		:actions="[
			{ label: t('Yes'), variant: 'solid', onClick: confirm },
			{ label: t('No'), onClick: ({ close }) => close() },
		]"
	/>
</template>

<script setup lang="ts">
import { BottomSheet, Button, Dialog } from "frappe-ui";
import { ref } from "vue";
import { usePhone } from "../../composables/usePhone";
import { t } from "./translate";

// A prop, not an emit, so both shells can wait for the stop to end.
const props = defineProps<{ onConfirm: () => Promise<void> }>();

const open = defineModel<boolean>("open", { default: false });

const isPhone = usePhone();
const stopping = ref(false);

const message = t("This will terminate the job immediately and might be dangerous, are you sure?");

async function confirm() {
	if (stopping.value) return;
	stopping.value = true;
	try {
		await props.onConfirm();
	} finally {
		stopping.value = false;
	}
}
</script>
