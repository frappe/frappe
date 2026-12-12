<template>
	<SettingsPage :title="title" :description="description" :back="back" @back="emit('close')">
		<slot />
		<form
			v-if="doc"
			ref="form"
			:class="
				rows
					? 'divide-y divide-outline-gray-1 border-t border-outline-gray-1'
					: 'mt-2 flex flex-col gap-4.5'
			"
			@submit.prevent="save"
		>
			<div
				v-if="doc.is_system_generated"
				class="rounded-6 border border-outline-gray-2 bg-surface-gray-1 px-3 py-2 text-sm text-ink-gray-7"
			>
				{{ __("Comes with an app, so greyed-out fields can't be changed.") }}
			</div>
			<div
				v-if="notice"
				class="rounded-6 border border-outline-gray-2 bg-surface-gray-1 px-3 py-2 text-sm text-ink-gray-7"
			>
				{{ notice }}
			</div>
			<template v-for="field in visibleFields" :key="field.name">
				<SettingsRow
					v-if="rows && !field.beside"
					:title="field.label"
					:description="field.description"
				>
					<div class="flex items-center gap-2">
						<KeyButton
							v-if="keyFor(field) && canWrite"
							:key="doc[field.name]"
							:label="__('{0} API key', [doc[field.name]])"
							:saved="keySaved(field)"
							:link="keyFor(field)?.links?.[String(doc[field.name])]"
							@save="(key) => saveKey(field, key)"
							@cancel="doc[field.name] = JSON.parse(original)[field.name]"
						/>
						<FieldControl
							:field="{ ...field, label: '', description: '' }"
							:doc="doc"
							:disabled="!canWrite || isLocked(field)"
							variant="subtle"
							class="w-48"
						/>
					</div>
				</SettingsRow>
				<FieldControl
					v-else-if="!rows"
					:field="withNote(field)"
					:doc="doc"
					:disabled="!canWrite || isLocked(field)"
				/>
			</template>
		</form>
		<div v-else-if="error" class="py-8 text-center text-sm text-ink-gray-5">
			{{ error }}
		</div>
		<div
			v-else
			class="flow-late-reveal flex items-center justify-center gap-2 py-8 text-sm text-ink-gray-5"
		>
			<LoadingIndicator class="h-[1.15em] w-[1.15em]" />
			{{ __("Loading…") }}
		</div>
		<template v-if="doc" #footer>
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
			<span class="min-w-0 flex-1"><ErrorMessage :message="error" /></span>
			<Button
				v-if="canDelete"
				variant="ghost"
				theme="red"
				:label="__('Delete')"
				@click="remove"
			/>
			<!-- a narrow frame's header leads back to the list instead -->
			<Button
				v-if="!spec.single"
				variant="outline"
				:label="__('Cancel')"
				class="max-md:hidden"
				@click="emit('close')"
			/>
			<Button
				v-if="canWrite"
				variant="solid"
				:label="isNew ? __('Create') : __('Save')"
				:loading="saving"
				:disabled="!dirty"
				@click="save"
			/>
		</template>
	</SettingsPage>
</template>

<script setup lang="ts">
import { Button, ErrorMessage, LoadingIndicator } from "frappe-ui";
import { computed, type PropType } from "vue";
import { translate as __ } from "../../utils/translate";
import FieldControl from "./FieldControl.vue";
import { useFlowSettingsHost } from "./host";
import KeyButton from "./KeyButton.vue";
import { useRecord } from "./records";
import SettingsPage from "./SettingsPage.vue";
import SettingsRow from "./SettingsRow.vue";
import type { Field, Spec } from "./specs";

// One document of the spec's doctype, as a settings page (see useRecord). The default slot
// renders above the fields, for a page's own tabs.
const props = defineProps({
	spec: { type: Object as PropType<Spec>, required: true },
	name: { type: String, default: null },
	title: { type: String, required: true },
	description: { type: String, default: "" },
	back: { type: String, default: "" }, // the way back to a list, when there is one
	rows: { type: Boolean, default: false }, // each field beside its label, as a settings row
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
