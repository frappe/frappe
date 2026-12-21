<!-- The Barcode fieldtype. The person types or scans a code; the bars are drawn under the input, and in a panel row
     in a hover card from the barcode icon. It stores desk's markup, `<svg data-barcode-value="…">`: the kit reads the
     code out of it and draws the bars again, so stored markup never goes into the page. -->
<template>
	<div v-if="readView" class="space-y-1.5">
		<InputLabel v-if="field.label" :id="labelId" :label="field.label" :required="field.reqd" />
		<div :style="barsSpace">
			<svg
				v-show="drawable"
				ref="bars"
				role="img"
				:aria-label="draft"
				data-slot="bars"
				class="block h-auto max-w-full"
			/>
		</div>
		<InputDescription
			v-if="field.description && !error?.length"
			:id="descriptionId"
			:description="field.description"
		>
			<FieldDescription :html="field.description" />
		</InputDescription>
		<InputError v-if="errorLines.length" :id="errorMessageId" :lines="errorLines" />
	</div>
	<ReadValue
		v-else-if="field.readOnly && !panel"
		:text="draft"
		placeholder="—"
		:label="field.label"
		:description="field.description"
		:required="field.reqd"
		:error="error"
	/>
	<div v-else>
		<TextInput
			:modelValue="draft"
			v-bind="frame"
			:placeholder="placeholder"
			:required="field.reqd"
			:disabled="field.readOnly"
			@update:modelValue="onInput"
			@change="commit"
			@focus="load"
		>
			<template v-if="!panel && field.description && !shownError" #description>
				<FieldDescription :html="field.description" />
			</template>
			<template v-if="!panel" #prefix>
				<span
					class="lucide-barcode pointer-events-none size-3.5 shrink-0"
					:class="draft ? 'text-ink-gray-7' : 'text-ink-gray-5'"
					aria-hidden="true"
				/>
			</template>
			<!-- In a panel row the icon goes at the end, where the row at rest draws it too, so the code stays put. -->
			<template v-else #suffix>
				<BarcodeMark :code="draft" :options="field.options" :hideError="dirty" />
			</template>
		</TextInput>
		<div v-if="!panel && (drawable || pending)" class="mt-2" :style="barsSpace">
			<svg
				v-show="drawable"
				ref="bars"
				data-slot="bars"
				aria-hidden="true"
				class="block h-auto max-w-full"
			/>
		</div>
	</div>
</template>

<script setup lang="ts">
import { computed, inject, ref, shallowRef, useId, watch } from "vue";
import { TextInput } from "frappe-ui";
import { InputDescription, InputError, InputLabel } from "frappe-ui/experimental";
import BarcodeMark from "./BarcodeMark.vue";
import FieldDescription from "./FieldDescription.vue";
import ReadValue from "./ReadValue.vue";
import { useInputFrame } from "./inputFrame";
import { DocKey, UpdateKey } from "./types";
import type { FieldComponentEmits, FieldComponentProps } from "./types";
import {
	barcodeHeight,
	barcodeSettings,
	barcodeValue,
	loadJsBarcode,
	loadedJsBarcode,
	readBarcode,
} from "./barcode";
import type { JsBarcode } from "./barcode";
import { translate as __ } from "../../utils/translate";

const props = defineProps<FieldComponentProps>();
const emit = defineEmits<FieldComponentEmits>();
const inputFrame = useInputFrame(props);
const update = inject(UpdateKey, null);
const doc = inject(DocKey, null);
const labelId = useId();
const descriptionId = useId();
const errorMessageId = useId();

const bars = ref<SVGSVGElement | null>(null);
const jsBarcode = shallowRef<JsBarcode | null>(loadedJsBarcode());
const loadFailed = ref(false);

// The input's text, which the bars follow.
const draft = ref(readBarcode(props.modelValue));
// Typed and not committed yet; a stored raw code is not rewritten until then.
const dirty = ref(false);
let lastEmitted: unknown = props.modelValue;

const settings = computed(() => barcodeSettings(props.field.options, draft.value));
const result = computed(() => barcodeValue(jsBarcode.value, draft.value, settings.value.options));
const pending = computed(() => !!draft.value && !jsBarcode.value && !loadFailed.value);
const drawable = computed(() => !!draft.value && !!jsBarcode.value && !result.value.error);
// The message waits for the commit: a code half typed is not yet wrong.
const committedError = computed(() => (dirty.value ? undefined : result.value.error));
const shownError = computed(() => (props.error?.length ? props.error : committedError.value));
const readView = computed(
	() => props.field.readOnly && !props.panel && (pending.value || drawable.value)
);

const errorLines = computed(() => [props.error ?? []].flat().filter(Boolean));

const placeholder = computed(() => {
	if (props.field.readOnly) return "—";
	if (props.field.placeholder) return props.field.placeholder;
	return props.panel ? __("Enter a code") : __("Enter or scan a code");
});

const frame = computed(() => {
	if (!props.panel) return { ...inputFrame.value, error: shownError.value };
	return committedError.value ? { ...inputFrame.value, "aria-invalid": true } : inputFrame.value;
});

// Keeps the bars' height while JsBarcode loads, so the form does not jump when they draw.
const barsSpace = computed(() =>
	pending.value ? { height: `${barcodeHeight(settings.value.options)}px` } : undefined
);

function load() {
	if (jsBarcode.value || loadFailed.value) return Promise.resolve();
	return loadJsBarcode().then(
		(loaded) => {
			jsBarcode.value = loaded;
		},
		(reason) => {
			// As desk does without its library: the typed text is stored as it is.
			console.error(reason);
			loadFailed.value = true;
		}
	);
}

if (draft.value) load();

watch(
	[bars, drawable, draft, settings],
	() => {
		if (bars.value && drawable.value)
			jsBarcode.value!(bars.value, draft.value, settings.value.options);
	},
	{ flush: "post" }
);

// frappe-ui's TextInput sends the value again on `change`; only a new one is an edit.
function onInput(value: string) {
	if (value === draft.value) return;
	dirty.value = true;
	draft.value = value;
	load();
}

// Each keystroke writes at once, as a Data field does: a row closed by an outside press keeps every character,
// and the row's Escape restores the old value. It writes again when JsBarcode loads.
watch(
	() => result.value.value,
	(value) => dirty.value && write(value),
	{ flush: "sync" }
);

// Synchronous once JsBarcode is loaded (the focus loads it): a closing row removes the input, and the `change`
// that fires then must reach the row before the control unmounts.
async function commit() {
	if (!dirty.value) return;
	if (draft.value && !jsBarcode.value) await load();
	dirty.value = false;
	if (isCancelled()) return;
	const { value } = result.value;
	write(value);
	setCompanion();
	emit("change", value);
}

function write(value: string | null) {
	lastEmitted = value;
	emit("update:modelValue", value);
}

// A panel row's Escape puts the old code back on the record, then removes the input, whose `change` still
// comes: the record no longer holds what this control wrote.
function isCancelled() {
	const record = props.row ?? doc?.value;
	const { fieldname } = props.field;
	return !!record && fieldname in record && record[fieldname] !== lastEmitted;
}

// Set on commit only, so a cancelled edit leaves it alone. In a grid cell it is the row's field, written as
// the grid writes a cell.
function setCompanion() {
	const { valueField } = settings.value;
	if (!valueField) return;
	if (props.row) props.row[valueField] = draft.value || null;
	else update?.(valueField, draft.value || null);
}

// A value set from outside (a script, a reload) replaces the typed code, and any edit in progress.
watch(
	() => props.modelValue,
	(value) => {
		if (value === lastEmitted) return;
		lastEmitted = value;
		draft.value = readBarcode(value);
		dirty.value = false;
		if (draft.value) load();
	}
);
</script>
