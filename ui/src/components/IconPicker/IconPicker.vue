<!-- Picks an icon from any trigger, such as a click on an icon: a popover with a search line and the icon grid, or a
     bottom sheet on a phone. The trigger goes in the default slot. Emits `pick` with the bare name and closes. -->
<template>
	<template v-if="isPhone">
		<Slot @click="open = true"><slot :open="open" /></Slot>
		<BottomSheet v-model:open="open" :title="__('Choose an icon')">
			<IconPickerPanel :value="value" phone @pick="pick" />
		</BottomSheet>
	</template>
	<Popover v-else v-model:open="open" :side="side" :align="align">
		<template #trigger><slot :open="open" /></template>
		<IconPickerPanel :value="value" @pick="pick" />
	</Popover>
</template>

<script setup lang="ts">
import { BottomSheet, Popover } from "frappe-ui";
import { Slot } from "reka-ui";
import { usePhone } from "../../composables/usePhone";
import { translate as __ } from "../../utils/translate";
import IconPickerPanel from "./IconPickerPanel.vue";
import { loadIcons } from "./iconSource";

withDefaults(
	defineProps<{
		/** The current icon's bare name, such as `mail`; drawn selected. */
		value?: string | null;
		side?: "top" | "right" | "bottom" | "left";
		align?: "start" | "center" | "end";
	}>(),
	{ value: null, side: "bottom", align: "start" }
);

const emit = defineEmits<{ pick: [name: string] }>();

const open = defineModel<boolean>("open", { default: false });
const isPhone = usePhone();

void loadIcons();

function pick(name: string) {
	open.value = false;
	emit("pick", name);
}
</script>
