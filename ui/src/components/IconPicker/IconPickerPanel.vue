<!-- The picker's body for a popover or a sheet: a search line and the icon grid. Arrow keys in the search move
     through the grid and Enter picks. -->
<template>
	<div class="flex flex-col gap-2" :class="phone ? 'px-4 pb-6' : 'w-[19rem] p-2'">
		<TextInput
			v-model="query"
			:size="phone ? 'lg' : 'md'"
			:placeholder="__('Search icons')"
			:aria-label="__('Search icons')"
			role="combobox"
			aria-expanded="true"
			:aria-controls="grid?.listId"
			:aria-activedescendant="grid?.highlightedId"
			@keydown="onKeydown"
		>
			<template #prefix>
				<span class="lucide-search size-4 text-ink-gray-5" aria-hidden="true" />
			</template>
		</TextInput>
		<div class="overflow-y-auto" :class="phone ? 'max-h-[60vh]' : 'max-h-72'">
			<IconGrid ref="grid" :query="query" :value="value" @pick="emit('pick', $event)" />
		</div>
	</div>
</template>

<script setup lang="ts">
import { ref } from "vue";
import { TextInput } from "frappe-ui";
import { translate as __ } from "../../utils/translate";
import IconGrid from "./IconGrid.vue";

defineProps<{
	value?: string | null;
	/** Drawn in a bottom sheet: wider gutters and a taller grid. */
	phone?: boolean;
}>();

const emit = defineEmits<{ pick: [name: string] }>();

const query = ref("");
const grid = ref<InstanceType<typeof IconGrid> | null>(null);

function onKeydown(event: KeyboardEvent) {
	if (event.key === "Enter") {
		if (grid.value?.pickHighlighted()) event.preventDefault();
	} else if (grid.value?.move(event.key)) event.preventDefault();
}
</script>
