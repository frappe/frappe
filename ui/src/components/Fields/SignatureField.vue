<!-- The Signature fieldtype. It stores a PNG data URL, as desk's pad does. The form shows the
     signature; signing happens in a pad (a Dialog, a BottomSheet on a phone) that loads on first open.
     Strokes are stored dark on a clear background and shown light in dark mode. -->
<template>
	<div>
		<!-- A panel row draws the signature at row height, or the pen and "Add signature"; × sits at the right
		     edge on hover and focus, on editable rows only. A click opens the pad. -->
		<div v-if="panel" class="group flex h-7 w-full min-w-0 items-center">
			<button
				type="button"
				:disabled="field.readOnly"
				data-slot="control"
				class="flex h-full min-w-0 flex-1 items-center gap-2 ps-2 pe-2 text-start text-base focus:outline-none"
				:class="field.readOnly ? 'cursor-default' : 'cursor-pointer'"
				:aria-invalid="error?.length ? true : undefined"
				:aria-describedby="error?.length ? errorId : undefined"
				@click="openPad"
			>
				<span v-if="field.label" class="sr-only">{{ `${field.label}: ` }}</span>
				<img
					v-if="modelValue"
					:src="modelValue"
					:alt="__('Signed')"
					class="h-5 w-auto max-w-40 object-contain object-left dark:invert"
				/>
				<template v-else>
					<span
						v-if="!field.readOnly"
						class="lucide-pen-line pointer-events-none size-3.5 shrink-0 text-ink-gray-5"
						aria-hidden="true"
					/>
					<span class="truncate text-ink-gray-4">{{ placeholder }}</span>
				</template>
			</button>
			<span
				v-if="!field.readOnly && modelValue"
				class="flex shrink-0 items-center pe-2 opacity-0 focus-within:opacity-100 group-focus-within:opacity-100 group-hover:opacity-100"
			>
				<button
					type="button"
					:aria-label="__('Clear')"
					:title="__('Clear')"
					data-slot="clear"
					class="grid size-4 place-items-center rounded-1 text-ink-gray-5 hover:text-ink-gray-7 focus:outline-none focus-visible:ring-2 focus-visible:ring-outline-gray-3"
					@click.stop="clear"
				>
					<span class="lucide-x size-3.5" />
				</button>
			</span>
		</div>
		<!-- Signed, the image is the field: the inputs' own surface, a click opens the pad. -->
		<div v-else-if="modelValue" class="space-y-1.5">
			<InputLabel
				v-if="field.label"
				:id="labelId"
				:label="field.label"
				:required="field.reqd"
			/>
			<div class="group relative">
				<div
					v-if="field.readOnly"
					data-slot="control"
					role="img"
					:aria-labelledby="field.label ? labelId : undefined"
					:class="signedBox"
				>
					<img :src="modelValue" :alt="__('Signed')" :class="signedImage" />
				</div>
				<button
					v-else
					type="button"
					data-slot="control"
					:class="[
						signedBox,
						'cursor-pointer hover:bg-surface-gray-3 focus:outline-none focus-visible:border-outline-gray-4 focus-visible:shadow-sm',
					]"
					:aria-labelledby="field.label ? `${labelId} ${imageId}` : undefined"
					:aria-describedby="describedBy"
					:aria-invalid="errorLines.length ? true : undefined"
					@click="openPad"
				>
					<img
						:id="imageId"
						:src="modelValue"
						:alt="__('Signed')"
						:class="signedImage"
					/>
				</button>
				<div
					v-if="!field.readOnly"
					class="absolute end-1.5 top-1.5 flex gap-0.5 opacity-0 group-focus-within:opacity-100 group-hover:opacity-100"
				>
					<Button
						variant="ghost"
						icon="lucide-pen-line"
						:label="__('Sign again')"
						:tooltip="__('Sign again')"
						@click="openPad"
					/>
					<Button
						variant="ghost"
						icon="lucide-x"
						:label="__('Clear')"
						:tooltip="__('Clear')"
						data-slot="clear"
						@click="clear"
					/>
				</div>
			</div>
			<InputDescription
				v-if="field.description && !errorLines.length"
				:id="descriptionId"
				:description="field.description"
			>
				<FieldDescription :html="field.description" />
			</InputDescription>
			<InputError v-if="errorLines.length" :id="errorMessageId" :lines="errorLines" />
		</div>
		<!-- Empty: a read-only TextInput draws the label, description, required star and error as every
		     input does. The value is never typed: a click, Enter or Space opens the pad. -->
		<TextInput
			v-else
			modelValue=""
			:label="field.label"
			:description="field.description"
			:placeholder="placeholder"
			:required="field.reqd"
			:error="error"
			readonly
			:class="field.readOnly ? null : '[&_input]:cursor-pointer'"
			@click="openPad"
			@keydown.enter.prevent="openPad"
			@keydown.space.prevent="openPad"
		>
			<template v-if="field.description && !error?.length" #description>
				<FieldDescription :html="field.description" />
			</template>
			<template v-if="!field.readOnly" #prefix>
				<span
					class="lucide-pen-line pointer-events-none size-3.5 shrink-0 text-ink-gray-5"
					aria-hidden="true"
				/>
			</template>
		</TextInput>

		<SignaturePad
			v-if="padMounted"
			v-model:open="padOpen"
			:title="field.label || __('Signature')"
			:value="modelValue || null"
			@save="onSave"
		/>
	</div>
</template>

<script setup lang="ts">
import { computed, defineAsyncComponent, ref, useId } from "vue";
import { Button, TextInput } from "frappe-ui";
import { InputDescription, InputError, InputLabel } from "frappe-ui/experimental";
import FieldDescription from "./FieldDescription.vue";
import { translate as __ } from "../../utils/translate";
import type { FieldComponentEmits, FieldComponentProps } from "./types";

const SignaturePad = defineAsyncComponent(() => import("./SignaturePad.vue"));

const props = defineProps<FieldComponentProps>();
const emit = defineEmits<FieldComponentEmits>();

const labelId = useId();
const imageId = useId();
const descriptionId = useId();
const errorMessageId = useId();

const signedBox =
	"flex h-22 w-full items-center rounded-4 border border-transparent bg-surface-gray-2 px-3 py-2";
const signedImage = "h-full w-auto max-w-full object-contain object-left dark:invert";

const padMounted = ref(false);
const padOpen = ref(false);

const placeholder = computed(() =>
	props.field.readOnly ? "—" : props.field.placeholder || __("Add signature")
);

const errorLines = computed<string[]>(() => {
	const error = props.error;
	if (!error) return [];
	return Array.isArray(error) ? error : [error];
});

const describedBy = computed(() => {
	if (errorLines.value.length) return errorMessageId;
	return props.field.description ? descriptionId : undefined;
});

function openPad() {
	if (props.field.readOnly) return;
	padMounted.value = true;
	padOpen.value = true;
}

// Save with nothing changed hands back the stored value: no commit.
function onSave(next: string | null) {
	if (next !== (props.modelValue || null)) commit(next);
}

function clear() {
	commit(null);
}

function commit(next: string | null) {
	emit("update:modelValue", next);
	emit("change", next);
}
</script>
