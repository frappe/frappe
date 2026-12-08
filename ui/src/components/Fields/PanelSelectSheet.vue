<!-- A side panel row's Select on a phone: its choices in a frappe-ui BottomSheet instead of the list
     over the row, titled by the row's label. An empty choice is offered as Clear,
     unless the field is required. A sheet closed with nothing picked closes the row's editor, as Esc
     does on a computer. -->
<template>
	<BottomSheet v-model:open="open" :title="title">
		<div class="flex flex-col px-2 pb-8" data-panel-select-sheet>
			<!-- A native button around each row: an app that registers frappe-ui's Button globally
			     would turn ItemListRow's `as="button"` into that component. -->
			<button
				v-for="choice in rows"
				:key="choice.value"
				type="button"
				:class="ROW_BUTTON"
				:aria-pressed="choice.value === value"
				@click="pick(choice.value)"
			>
				<ItemListRow
					size="lg"
					:selected="choice.value === value"
					:class="{ 'hover:bg-surface-gray-2': choice.value !== value }"
				>
					<span class="block truncate text-ink-gray-8">{{ choice.label }}</span>
					<template v-if="choice.value === value" #suffix>
						<span class="lucide-check size-4 text-ink-gray-7" aria-hidden="true" />
					</template>
				</ItemListRow>
			</button>
			<button
				v-if="clearable"
				type="button"
				:class="[ROW_BUTTON, 'mt-1 border-t border-outline-gray-1 pt-1']"
				data-slot="clear"
				@click="pick('')"
			>
				<ItemListRow size="lg" class="gap-3 hover:bg-surface-gray-2">
					<template #prefix
						><span class="lucide-x size-4" aria-hidden="true"
					/></template>
					{{ __("Clear") }}
				</ItemListRow>
			</button>
		</div>
	</BottomSheet>
</template>

<script setup lang="ts">
import { computed, inject, watch } from "vue";
import { BottomSheet, ItemListRow } from "frappe-ui";
import { translate as __ } from "../../utils/translate";
import { fieldBoxKey } from "./fieldBox";
import type { OptionChoice } from "./types";

const props = defineProps<{
	/** The row's label. */
	title?: string;
	choices: OptionChoice[];
	value: string | null;
	required?: boolean;
}>();

const emit = defineEmits<{ pick: [value: string] }>();
const open = defineModel<boolean>("open", { default: false });

const ROW_BUTTON =
	"block w-full rounded-4 text-start outline-none focus-visible:ring-2 focus-visible:ring-outline-gray-3";

// The row's box, which holds the Select's trigger.
const box = inject(fieldBoxKey, null);

const rows = computed(() => props.choices.filter((choice) => choice.value !== ""));

const clearable = computed(
	() => !!props.value && !props.required && props.choices.some((choice) => choice.value === "")
);

// Set when a pick ends the sheet, so its close is not a dismiss.
let picked = false;

function pick(choice: string) {
	picked = choice !== (props.value ?? "");
	open.value = false;
	if (picked) emit("pick", choice);
}

// Esc, a swipe or an outside tap close the sheet away from the row, so the row's own Esc never
// runs: the sheet sends it to the row's cell. It does not bubble and is already cancelled, so a
// dialog around the panel, which reka closes on an Esc nothing cancelled, stays open.
watch(open, (isOpen) => {
	if (isOpen) picked = false;
	else if (!picked) cancelRow();
});

function cancelRow() {
	const cell = box?.value?.querySelector("[data-slot=trigger]")?.closest("[data-fieldname]");
	const escape = new KeyboardEvent("keydown", { key: "Escape", cancelable: true });
	escape.preventDefault();
	cell?.dispatchEvent(escape);
}
</script>
