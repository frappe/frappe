<!-- The Icon fieldtype. The field is the search input, as a Link field is: typing filters the icon grid that opens
     under it, arrow keys move through the grid and Enter picks. It stores bare names (`mail`, or a Custom Icon's
     `icon_name`), as desk does. On a phone a tap opens the picker in a bottom sheet. -->
<template>
	<Popover
		v-model:open="open"
		trigger="manual"
		:autoFocus="false"
		:reference="row ?? undefined"
		side="bottom"
		align="start"
	>
		<!-- A wrapper takes the trigger's attributes: TextInput would pass them to its input, over `data-slot="control"`. -->
		<template #trigger>
			<div>
				<TextInput
					ref="input"
					v-bind="frame"
					:modelValue="text"
					:placeholder="field.readOnly ? '' : field.placeholder || __('Choose an icon')"
					:required="field.reqd"
					:disabled="field.readOnly"
					:readonly="isPhone || undefined"
					role="combobox"
					aria-autocomplete="list"
					:aria-expanded="open"
					:aria-controls="open ? grid?.listId : undefined"
					:aria-activedescendant="open ? grid?.highlightedId : undefined"
					@update:modelValue="onInput"
					@click="openPicker"
					@keydown="onKeydown"
					@blur="onBlur"
				>
					<template v-if="!panel && field.description && !error?.length" #description>
						<FieldDescription :html="field.description" />
					</template>
					<template #prefix>
						<SpriteIcon v-if="value" :name="value" class="text-ink-gray-7" />
						<span
							v-else
							class="lucide-circle-dashed size-4 text-ink-gray-4"
							aria-hidden="true"
						/>
					</template>
				</TextInput>
			</div>
		</template>
		<div
			class="max-h-72 w-[19rem] overflow-y-auto p-2"
			data-icon-field-grid
			@mousedown.prevent
		>
			<IconGrid ref="grid" :query="query" :value="value" @pick="pick" />
		</div>
	</Popover>
	<BottomSheet
		v-if="isPhone"
		v-model:open="sheetOpen"
		:title="field.label || __('Choose an icon')"
	>
		<IconPickerPanel
			:value="value"
			phone
			:clearable="!field.reqd && !!value"
			@pick="pick"
			@clear="clear"
		/>
	</BottomSheet>
</template>

<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue";
import { BottomSheet, Popover, TextInput } from "frappe-ui";
import IconGrid from "../IconPicker/IconGrid.vue";
import IconPickerPanel from "../IconPicker/IconPickerPanel.vue";
import SpriteIcon from "../IconPicker/SpriteIcon.vue";
import { loadIcons } from "../IconPicker/iconSource";
import { usePhone } from "../../composables/usePhone";
import { translate as __ } from "../../utils/translate";
import FieldDescription from "./FieldDescription.vue";
import { useInputFrame } from "./inputFrame";
import type { FieldComponentEmits, FieldComponentProps } from "./types";

const props = defineProps<FieldComponentProps>();
const emit = defineEmits<FieldComponentEmits>();

const frame = useInputFrame(props);
const isPhone = usePhone();
const input = ref<InstanceType<typeof TextInput> | null>(null);
const grid = ref<InstanceType<typeof IconGrid> | null>(null);
const row = ref<HTMLElement | null>(null);

const open = ref(false);
const sheetOpen = ref(false);
// What the person typed since the grid opened; `null` while the input shows the value.
const typed = ref<string | null>(null);

const value = computed(() => (props.modelValue as string | null) || null);
const text = computed(() => typed.value ?? value.value ?? "");
const query = computed(() => typed.value ?? "");

void loadIcons();

// The grid sits under the input's own row, not under its label and description.
onMounted(() => (row.value = input.value?.inputElement?.parentElement ?? null));

watch(open, (isOpen) => {
	if (!isOpen) typed.value = null;
});

function openPicker() {
	if (props.field.readOnly) return;
	if (isPhone.value) sheetOpen.value = true;
	else open.value = true;
}

function onInput(next: string) {
	if (isPhone.value) return;
	typed.value = next;
	open.value = true;
}

function onKeydown(event: KeyboardEvent) {
	if (isPhone.value || props.field.readOnly) return;
	if (!open.value) {
		if (event.key !== "ArrowDown" && event.key !== "ArrowUp") return;
		open.value = true;
		event.preventDefault();
	} else if (event.key === "Enter") {
		if (grid.value?.pickHighlighted()) event.preventDefault();
	} else if (grid.value?.move(event.key)) event.preventDefault();
}

// Leaving with the text emptied clears the field; leaving with a search unpicked keeps the value.
function onBlur() {
	if (isPhone.value) return;
	if (typed.value?.trim() === "" && value.value) commit(null);
	open.value = false;
}

// The sheet's Clear: on a phone the input is read-only, so it is the only way to empty the field.
function clear() {
	sheetOpen.value = false;
	commit(null);
}

function pick(name: string) {
	open.value = false;
	sheetOpen.value = false;
	typed.value = null;
	if (name !== value.value) commit(name);
}

function commit(next: string | null) {
	emit("update:modelValue", next);
	emit("change", next);
}
</script>
