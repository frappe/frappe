<!-- A picker's box on a phone: the value and a chevron, drawn like frappe-ui's Select trigger, with
     the field's label, description and error around it. A tap opens the picker's sheet. In a panel
     row it is a ghost box with no label; `FieldBox` draws its hover and focus. -->
<template>
	<div ref="root" :class="panel ? 'w-full min-w-0' : 'space-y-1.5'">
		<FormLabel v-if="label && !panel" :id="triggerId" :label="label" :required="required" />
		<!-- The box opens the sheet; its button takes focus and keys, a suffix link sits beside it. -->
		<div
			data-slot="trigger"
			:data-state="open ? 'open' : 'closed'"
			class="flex min-h-7 w-full min-w-0 items-center gap-2 rounded-4 px-2 text-base text-ink-gray-8"
			:class="[
				panel ? 'py-1' : 'border ring-outline-gray-3 has-[:focus-visible]:ring-2',
				panel || disabled
					? 'border-transparent'
					: 'border-[--surface-gray-2] bg-surface-gray-2 hover:border-outline-elevation-2 hover:bg-surface-gray-3',
				!panel && disabled ? 'bg-surface-gray-1' : '',
				disabled ? 'cursor-not-allowed text-ink-gray-4' : 'cursor-pointer',
			]"
			@click="open = !disabled"
		>
			<button
				:id="triggerId"
				ref="button"
				type="button"
				:disabled="disabled"
				aria-haspopup="dialog"
				:aria-label="panel ? rowLabel : undefined"
				:aria-expanded="open"
				:aria-invalid="error?.length ? true : undefined"
				:aria-describedby="describedBy"
				class="flex min-w-0 flex-1 items-center gap-2 text-left outline-none disabled:cursor-not-allowed"
			>
				<slot name="prefix" />
				<span :id="valueId" class="flex min-w-0 flex-1 flex-wrap items-center gap-1">
					<slot>
						<span class="truncate" :class="{ 'text-ink-gray-4': !text }">
							{{ text || placeholder || __("Select") }}
						</span>
					</slot>
				</span>
			</button>
			<slot name="suffix" />
			<span
				data-slot="chevron"
				class="lucide-chevron-down size-4 shrink-0 text-ink-gray-4"
				aria-hidden="true"
			/>
		</div>
		<template v-if="!panel">
			<p
				v-if="($slots.description || description) && !error?.length"
				:id="descriptionId"
				class="text-p-sm text-ink-gray-6"
			>
				<slot name="description">{{ description }}</slot>
			</p>
			<ErrorMessage :id="errorId" :message="error" />
		</template>
		<!-- The picker's sheet, inside this root so the picker stays one element for its attributes. -->
		<slot name="sheet" :row-label="rowLabel" :dismiss="dismiss" />
	</div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref, useId } from "vue";
import { ErrorMessage, FormLabel } from "frappe-ui";
import { translate as __ } from "../../utils/translate";
import type { FieldError } from "../Fields/types";

const props = defineProps<{
	/** What the box shows; the default slot replaces it, such as chips. */
	text?: string | null;
	placeholder?: string;
	label?: string;
	description?: string;
	required?: boolean;
	error?: FieldError;
	disabled?: boolean;
	/** In a panel row: a ghost box, no label, description or error text. */
	panel?: boolean;
	/** A panel row's error message, which the box points at. */
	panelErrorId?: string;
}>();

const open = defineModel<boolean>("open", { default: false });
const root = ref<HTMLElement | null>(null);
const button = ref<HTMLButtonElement | null>(null);
// A panel row draws the field's label beside the box, not in it: it names the box and the sheet.
const rowLabel = ref<string>();
onMounted(() => {
	if (props.panel)
		rowLabel.value = root.value?.closest<HTMLElement>("[data-label]")?.dataset.label;
});

const triggerId = useId();
const valueId = useId();
const descriptionId = useId();
const errorId = useId();

// A label names the button, so the value is read as its description, then any message.
const describedBy = computed(() => {
	const named = props.panel ? !!rowLabel.value : !!props.label;
	const message = props.panel
		? props.error?.length && props.panelErrorId
		: props.error?.length
		? errorId
		: props.description && descriptionId;
	return [named && valueId, message].filter(Boolean).join(" ") || undefined;
});

/**
 * The sheet closed with nothing picked. A panel row leaves its editor on Esc, which the sheet's
 * own Esc, swipe or outside tap never bring to the row, so the box sends it.
 */
function dismiss() {
	if (!props.panel) return;
	button.value?.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
}

defineExpose({ focus: () => button.value?.focus() });
</script>
