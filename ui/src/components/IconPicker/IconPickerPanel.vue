<!-- The picker's body for a popover or a sheet: a search row and the icon grid. Arrow keys in the search move
     through the grid and Enter picks. -->
<template>
	<div class="flex flex-col" :class="phone ? 'pb-6' : 'w-[19rem]'">
		<!-- frappe-ui's in-popover search row (Combobox button mode), which no component exports on its own. -->
		<div
			data-slot="search"
			class="flex items-center gap-2 border-b border-outline-gray-1"
			:class="phone ? 'px-4' : 'px-3'"
		>
			<span class="lucide-search size-4 shrink-0 text-ink-gray-5" aria-hidden="true" />
			<input
				v-model="query"
				type="text"
				autocomplete="off"
				:placeholder="__('Search icons')"
				:aria-label="__('Search icons')"
				role="combobox"
				aria-expanded="true"
				:aria-controls="grid?.listId"
				:aria-activedescendant="grid?.highlightedId"
				class="min-w-0 flex-1 border-0 bg-transparent px-0 py-2 text-base text-ink-gray-8 outline-none placeholder:text-ink-gray-4 focus:ring-0"
				@keydown="onKeydown"
			/>
		</div>
		<div class="overflow-y-auto" :class="phone ? 'max-h-[60vh] px-2 pt-2' : 'max-h-72 p-2'">
			<IconGrid ref="grid" :query="query" :value="value" @pick="emit('pick', $event)" />
		</div>
		<div v-if="clearable" :class="phone ? 'px-2 pt-2' : 'px-2 pb-2'">
			<Button
				variant="ghost"
				:size="phone ? 'md' : 'sm'"
				iconLeft="lucide-x"
				:label="__('Clear')"
				data-slot="clear"
				@click="emit('clear')"
			/>
		</div>
	</div>
</template>

<script setup lang="ts">
import { ref } from "vue";
import { Button } from "frappe-ui";
import { translate as __ } from "../../utils/translate";
import IconGrid from "./IconGrid.vue";

defineProps<{
	value?: string | null;
	/** Drawn in a bottom sheet: wider gutters and a taller grid. */
	phone?: boolean;
	/** Offers Clear, which emits `clear`: for a field that may be empty. */
	clearable?: boolean;
}>();

const emit = defineEmits<{ pick: [name: string]; clear: [] }>();

const query = ref("");
const grid = ref<InstanceType<typeof IconGrid> | null>(null);

function onKeydown(event: KeyboardEvent) {
	if (event.key === "Enter") {
		if (grid.value?.pickHighlighted()) event.preventDefault();
	} else if (grid.value?.move(event.key)) event.preventDefault();
}
</script>
