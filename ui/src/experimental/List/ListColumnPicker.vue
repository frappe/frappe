<!-- Insert column's field picker: frappe-ui's Combobox, opened beside the header menu, level with
     the row that was picked, as a submenu would. The trigger is an invisible box laid there.
     Closing it without a pick (Escape, a click away) gives focus back to that row. A pick is
     reported once the picker has gone, so the menu below it is the top layer again. -->
<template>
	<Combobox
		v-model:open="open"
		:modelValue="null"
		:options="options"
		:placeholder="__('Search fields')"
		:emptyText="__('No fields to add')"
		side="right"
		align="start"
		:offset="4"
		@update:selectedOption="pick"
		@update:open="(isOpen: boolean) => !isOpen && row?.focus()"
	>
		<template #trigger>
			<div class="pointer-events-none fixed" :style="anchorStyle" aria-hidden="true" />
		</template>
	</Combobox>
</template>

<script setup lang="ts">
import { Combobox } from "frappe-ui";
import { computed, ref } from "vue";
import type { Column } from "../../components/ColumnSettings/types";
import { translate as __ } from "../../utils/translate";

const props = defineProps<{ columns: Column[] }>();

const emit = defineEmits<{ pick: [column: Column] }>();

const open = ref(false);
const row = ref<HTMLElement | null>(null);
const anchorStyle = ref<Record<string, string>>({});

const options = computed(() =>
	props.columns.map((column) => ({ label: column.label, value: column.fieldname }))
);

/** Opens beside the menu whose row has focus: the row a click or Enter just picked. */
function openBesideFocusedRow() {
	const menuRow = document.activeElement?.closest<HTMLElement>("[role='menuitem']");
	const menu = menuRow?.closest("[role='menu']");
	if (!menuRow || !menu) return;
	const rowBox = menuRow.getBoundingClientRect();
	const menuBox = menu.getBoundingClientRect();
	anchorStyle.value = {
		top: `${rowBox.top}px`,
		height: `${rowBox.height}px`,
		left: `${menuBox.left}px`,
		width: `${menuBox.width}px`,
	};
	row.value = menuRow;
	open.value = true;
}

async function pick(option: unknown) {
	const fieldname = (option as { value?: string } | null)?.value;
	const column = props.columns.find((entry) => entry.fieldname === fieldname);
	if (!column) return;
	row.value = null;
	open.value = false;
	// reka unmounts the popover over a chain of microtasks; a task later it is gone.
	await new Promise((resolve) => setTimeout(resolve));
	emit("pick", column);
}

defineExpose({ openBesideFocusedRow });
</script>
