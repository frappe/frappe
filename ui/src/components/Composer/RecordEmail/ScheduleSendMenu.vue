<!-- The chevron joined to Send: a slot today or tomorrow, confirmed first, or a time the reader picks. -->
<template>
	<ActionMenu :groups="groups" :title="__('Schedule send')" align="end">
		<Button
			variant="solid"
			icon="lucide-chevron-down"
			class="rounded-l-none border-l [border-left-color:color-mix(in_srgb,currentColor_15%,transparent)]"
			:label="__('Schedule send')"
			:tooltip="__('Schedule send')"
			:disabled="disabled"
			data-schedule-send
			@pointerdown="openedAt = dayjs()"
		/>
	</ActionMenu>
	<Dialog
		v-model:open="confirming"
		:title="__('Schedule email?')"
		:message="slot ? __('It will be sent on {0}.', [slot.label]) : ''"
		size="sm"
		:actions="[{ label: __('Schedule'), variant: 'solid', onClick: confirmSlot }]"
	/>
	<Dialog
		v-model:open="picking"
		:title="__('Schedule send')"
		size="sm"
		:actions="[
			{
				label: __('Schedule send'),
				variant: 'solid',
				disabled: !pickedInFuture,
				onClick: schedulePicked,
			},
		]"
	>
		<DateTimePicker
			v-model="picked"
			:placeholder="__('Pick date & time')"
			:isDateUnavailable="(date: Dayjs) => date.isBefore(dayjs(), 'day')"
		/>
		<ErrorMessage
			class="mt-2"
			:message="picked && !pickedInFuture ? __('Pick a time in the future') : ''"
		/>
	</Dialog>
</template>

<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { Button, DateTimePicker, Dialog, ErrorMessage, dayjs, type Dayjs } from "frappe-ui";
import ActionMenu from "../../ActionMenu/ActionMenu.vue";
import { translate as __ } from "../../../utils/translate";
import type { EmailSchedule } from "./emailPost";
import { emailSchedule, readerZone, scheduleGroups } from "./scheduleSlots";

defineProps<{ disabled?: boolean }>();
const emit = defineEmits<{ schedule: [schedule: EmailSchedule] }>();

const openedAt = ref(dayjs());
const picking = ref(false);
const picked = ref("");
const confirming = ref(false);
const slot = ref<EmailSchedule | null>(null);

watch(picking, (open) => {
	if (open) picked.value = "";
});

// Rebuilt as the menu opens, so "today" never goes stale.
const groups = computed(() => [
	...scheduleGroups(openedAt.value.tz(readerZone()), askSlot),
	{ items: [{ label: __("Custom date & time…"), onClick: () => (picking.value = true) }] },
]);

const pickedAt = computed(() => (picked.value ? dayjs.tz(picked.value, readerZone()) : null));
const pickedInFuture = computed(() => Boolean(pickedAt.value?.isAfter(dayjs())));

function askSlot(time: Dayjs) {
	slot.value = emailSchedule(time);
	confirming.value = true;
}

function confirmSlot() {
	confirming.value = false;
	if (slot.value) emit("schedule", slot.value);
}

// Checked again here: the time can pass while the dialog sits open.
function schedulePicked() {
	if (!pickedInFuture.value) return;
	picking.value = false;
	emit("schedule", emailSchedule(pickedAt.value as Dayjs));
}
</script>
