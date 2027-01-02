<template>
	<SettingsPage
		:title="title"
		:description="description"
		:back="back"
		:dirty="dirty"
		@back="leave"
	>
		<!-- a record's page: the way back is its name, with its actions and Save beside it; a page
		     with no way back keeps its heading and puts them at its right -->
		<template v-if="back || doc" #[headerSlot]="scope">
			<!-- the back button and Save overhang the row, so the title's middle is the list title's -->
			<div
				class="flex min-w-0 flex-1 flex-wrap items-center justify-between gap-x-4 gap-y-4.5"
			>
				<template v-if="back">
					<BackHeader
						v-if="!(scope as { headerBack?: boolean }).headerBack"
						:title="heading"
						:dirty="dirty"
						:disabled="saving"
						class="-my-1.5 min-w-0"
						@back="emit('close')"
					/>
					<!-- the phone dialog's header leads back already -->
					<div v-else class="flex min-w-0 items-center gap-2">
						<h2 class="truncate text-lg font-semibold text-ink-gray-8">
							{{ heading }}
						</h2>
						<Badge
							v-if="dirty"
							variant="subtle"
							theme="amber"
							size="sm"
							:label="__('Unsaved')"
						/>
					</div>
				</template>
				<div v-if="doc" :class="['flex flex-wrap items-center gap-2', { '-my-1': back }]">
					<!-- as on an SLA policy: saved with Save, so no confirm when it turns off -->
					<Switch
						v-if="enabledField"
						size="sm"
						control-position="start"
						:label="enabledField.label"
						:model-value="!!doc.enabled"
						:disabled="!canWrite || isLocked(enabledField)"
						class="me-2"
						@update:model-value="(on) => (doc!.enabled = on ? 1 : 0)"
					/>
					<Button
						v-for="action in actions"
						:key="action.label"
						variant="outline"
						:label="action.label"
						:loading="running === action.label"
						:disabled="dirty"
						:title="dirty ? __('Save first') : ''"
						@click="runAction(action)"
					/>
					<Button
						v-if="canWrite"
						variant="solid"
						:label="isNew ? __('Create') : __('Save')"
						:loading="saving"
						:disabled="!dirty"
						@click="save"
					/>
					<Dropdown v-if="menu.length" :options="menu" align="end">
						<Button
							variant="ghost"
							icon="lucide-ellipsis"
							:aria-label="__('More actions')"
						/>
					</Dropdown>
				</div>
			</div>
		</template>
		<slot />
		<form
			v-if="doc"
			ref="form"
			:class="
				!rows &&
				'mt-2 grid grid-cols-[repeat(auto-fill,minmax(min(100%,max(18rem,calc(50%_-_0.625rem))),1fr))] gap-x-5 gap-y-4.5'
			"
			@submit.prevent="save"
		>
			<ErrorMessage v-if="error" :message="error" class="col-span-full" />
			<Alert v-if="doc.is_system_generated" :class="BANNER">
				<template #prefix>
					<span class="lucide-lock size-4 text-ink-gray-7" aria-hidden="true" />
				</template>
				<template #title>
					{{ __("Comes with an app, so greyed-out fields can't be changed.") }}
				</template>
			</Alert>
			<Alert v-if="notice" :title="notice" theme="amber" :class="BANNER" />
			<template v-for="field in bodyFields" :key="field.name">
				<SettingsRow
					v-if="rows && !field.beside"
					:title="field.label"
					:description="withNote(field).description"
				>
					<div class="flex items-center gap-2">
						<KeyButton
							v-if="keyFor(field) && canWrite"
							:key="doc[field.name] as string"
							:label="__('{0} API key', [doc[field.name]])"
							:saved="keySaved(field)"
							:link="keyFor(field)?.links?.[String(doc[field.name])]"
							@save="(key) => saveKey(field, key)"
							@cancel="doc[field.name] = JSON.parse(original)[field.name]"
						/>
						<!-- FormControl makes select-like controls w-full, so the box sets the width -->
						<div class="w-48">
							<FieldControl
								:field="{ ...field, label: '', description: '' }"
								:doc="doc"
								:disabled="!canWrite || isLocked(field)"
								variant="subtle"
								class="w-full"
							/>
						</div>
					</div>
				</SettingsRow>
			</template>
			<template v-if="!rows">
				<FieldControl
					v-for="field in formFields"
					:key="field.name"
					:field="withNote(field)"
					:doc="doc"
					:disabled="!canWrite || isLocked(field)"
					:class="wide(field) && 'col-span-full'"
				/>
			</template>
		</form>
		<div v-else-if="error" class="py-8 text-center text-sm text-ink-gray-5">
			{{ error }}
		</div>
		<template v-if="!doc && !error" #center>
			<LoadingText class="flow-late-reveal" :text="__('Loading…')" />
		</template>
	</SettingsPage>
</template>

<script setup lang="ts">
import {
	Alert,
	Badge,
	Button,
	Dropdown,
	ErrorMessage,
	LoadingText,
	SettingsRow,
	Switch,
} from "frappe-ui";
import { computed, watch, type PropType } from "vue";
import { translate as __ } from "../../utils/translate";
import BackHeader from "../Settings/BackHeader.vue";
import { confirmDiscard } from "../Settings/confirmDiscard";
import FieldControl from "./FieldControl.vue";
import { useFlowSettingsHost } from "./host";
import KeyButton from "./KeyButton.vue";
import { useRecord } from "./records";
import SettingsPage from "./SettingsPage.vue";
import type { Field, Spec } from "./specs";

// One document of the spec's doctype, as a settings page (see useRecord). The default slot
// renders above the fields, for a page's own tabs.
const props = defineProps({
	spec: { type: Object as PropType<Spec>, required: true },
	name: { type: String as PropType<string | null>, default: null },
	title: { type: String, required: true },
	description: { type: String, default: "" },
	back: { type: String, default: "" }, // the way back to a list, when there is one
	rows: { type: Boolean, default: false }, // each field beside its label, as a settings row
	app: { type: [String, Array] as PropType<string | string[]>, default: undefined }, // a new record's
	menuItems: {
		type: Array as PropType<{ label: string; icon: string; onClick: () => void }[]>,
		default: () => [],
	},
});
const emit = defineEmits(["saved", "deleted", "close"]);
const {
	doc,
	original,
	form,
	error,
	saving,
	running,
	isNew,
	canWrite,
	canDelete,
	dirty,
	visibleFields,
	actions,
	isLocked,
	save,
	remove,
	runAction,
} = useRecord(props, emit);

// the phone dialog header's back (and the browser's) asks first, as BackHeader does on desktop
function leave() {
	if (!dirty.value) return emit("close");
	confirmDiscard(
		__("Are you sure you want to go back? Unsaved changes will be lost."),
		() => emit("close"),
		() => {}
	);
}

// a failed save or action reports only at the form's top, out of view in a scrolled body; after
// render, or scroll anchoring keeps the old view when the message is put in above it
watch(error, (message) => message && form.value?.scrollIntoView({ block: "start" }), {
	flush: "post",
});

// a dynamic slot name can't hold quotes
const headerSlot = computed(() => (props.back ? "title" : "actions"));

// a saved record is headed by its name as saved; a new one by the page's title
const heading = computed(() => {
	const field = props.spec.fields.find((f) => f.name === props.spec.titleField);
	const value = !isNew.value && doc.value && JSON.parse(original.value)[field?.name ?? "name"];
	if (!value) return props.title;
	const option = field?.options?.find((o) => typeof o === "object" && o.value === value);
	return option && typeof option === "object" ? option.label : String(value);
});

// shown only when it holds something
const menu = computed(() => [
	...props.menuItems,
	...(canDelete.value
		? [{ label: __("Delete"), icon: "lucide-trash-2", theme: "red" as const, onClick: remove }]
		: []),
]);

// Enabled is the header's switch, so the body leaves it out
const enabledField = computed(() => visibleFields.value.find((field) => field.name === "enabled"));
const bodyFields = computed(() =>
	visibleFields.value.filter((field) => field !== enabledField.value)
);

// switches lead the form; long fields take the full width
const formFields = computed(() => [
	...bodyFields.value.filter((field) => field.type === "check"),
	...bodyFields.value.filter((field) => field.type !== "check"),
]);
const WIDE = ["check", "code", "textarea", "multilink"];
function wide(field: Field) {
	const value = doc.value![field.name];
	// FieldControl shows such a read-only value as a textarea
	const long = typeof value === "string" && (value.includes("\n") || value.length > 80);
	return WIDE.includes(field.type) || (field.type === "readonly" && long);
}

// Alert's row layout is one fixed-height line that truncates; these notes wrap instead. Its
// gray-1 fill is the dark dialog's own colour, so gray-2 keeps the box seen.
const BANNER =
	"col-span-full bg-surface-gray-2 [&[data-layout=row]]:h-auto [&[data-layout=row]]:py-2 [&_[data-slot=title]]:whitespace-normal";

// why this record can't be used, when its spec knows one
const page = useFlowSettingsHost();
const notice = computed(
	() => (doc.value && props.spec.notice?.(doc.value, page.state.boot)) || ""
);

// a field's note on this record follows its description
function withNote(field: Field) {
	const note = field.note?.(doc.value!, page.state.boot);
	return note
		? { ...field, description: [field.description, note].filter(Boolean).join(" ") }
		: field;
}

// a field shown `beside` another is its key, asked for in a dialog; a key saved for another
// choice of that field is not one for this choice
function keyFor(field: Field) {
	return visibleFields.value.find((other) => other.beside === field.name);
}

function keySaved(field: Field) {
	return (
		!!doc.value![keyFor(field)!.name] &&
		doc.value![field.name] === JSON.parse(original.value)[field.name]
	);
}

function saveKey(field: Field, key: string) {
	doc.value![keyFor(field)!.name] = key;
	save();
}
</script>
