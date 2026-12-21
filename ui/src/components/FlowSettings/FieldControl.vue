<template>
	<FormControl
		v-if="field.type === 'readonly'"
		:type="readonlyText.includes('\n') || readonlyText.length > 80 ? 'textarea' : 'text'"
		:variant="variant"
		:label="field.label"
		:description="field.description"
		:model-value="readonlyText"
		disabled
	/>

	<!-- the switch centred on the label and its description, not on the label alone -->
	<label v-else-if="field.type === 'check'" class="flex items-center justify-between gap-4">
		<span class="flex flex-col gap-1">
			<span data-slot="label" class="text-base leading-tighter text-ink-gray-6">{{
				field.label
			}}</span>
			<span v-if="field.description" class="text-sm text-ink-gray-5">{{
				field.description
			}}</span>
		</span>
		<Switch
			size="sm"
			:model-value="!!doc[field.name]"
			:disabled="disabled"
			@update:model-value="(value) => (doc[field.name] = value ? 1 : 0)"
		/>
	</label>

	<div v-else-if="field.type === 'code'" class="flex flex-col gap-1">
		<FormLabel :label="field.label" :required="field.required" />
		<CodeField
			:model-value="(doc[field.name] as string) ?? ''"
			:language="field.language"
			:placeholder="field.placeholder"
			:disabled="disabled"
			@update:model-value="(value) => (doc[field.name] = value)"
		/>
		<span v-if="field.description" class="text-xs text-ink-gray-5">{{
			field.description
		}}</span>
	</div>

	<div v-else-if="field.type === 'attach'" class="flex flex-col gap-1">
		<FormLabel :label="field.label" :required="field.required" />
		<div class="flex min-w-0 items-center gap-3">
			<FileUploader
				:file-types="fileTypes"
				:private="true"
				@success="(file) => (doc[field.name] = file.file_url)"
			>
				<template #default="{ openFileSelector, uploading, progress }">
					<Button
						variant="outline"
						:loading="uploading"
						:label="
							uploading
								? __('Uploading {0}%', [progress])
								: doc[field.name]
								? __('Replace file')
								: __('Upload file')
						"
						:disabled="disabled"
						@click="openFileSelector"
					/>
				</template>
			</FileUploader>
			<a
				v-if="doc[field.name]"
				:href="doc[field.name] as string"
				target="_blank"
				class="truncate text-sm text-ink-gray-7 underline"
			>
				{{ fileName }}
			</a>
		</div>
	</div>

	<FormControl
		v-else-if="field.type === 'link'"
		type="combobox"
		:variant="variant"
		:label="field.label"
		:description="field.description"
		:required="field.required"
		:options="options"
		v-model:query="linkQuery"
		:filterable="false"
		:loading="linksLoading"
		:error="linksError"
		:model-value="doc[field.name] || null"
		:disabled="disabled"
		:placeholder="__('Select…')"
		@update:model-value="(value: unknown) => (doc[field.name] = value ?? '')"
	/>

	<!-- read-only, it still opens to show what is picked, with nothing to change -->
	<FormControl
		v-else-if="field.type === 'multilink'"
		type="multiselect"
		:variant="variant"
		:label="field.label"
		:description="field.description"
		:options="disabled ? picked : options"
		v-model:query="linkQuery"
		:filterable="false"
		:hide-search="disabled"
		:loading="linksLoading"
		:error="linksError"
		:model-value="doc[field.name] ?? []"
		:placeholder="__('Select…')"
		@update:model-value="(value: unknown) => (doc[field.name] = value ?? [])"
	>
		<template v-if="disabled" #footer />
	</FormControl>

	<FormControl
		v-else-if="field.type === 'select'"
		type="select"
		:variant="variant"
		:label="field.label"
		:description="field.description"
		:required="field.required"
		:options="field.options"
		:model-value="doc[field.name]"
		:disabled="disabled"
		@update:model-value="(value: unknown) => (doc[field.name] = value)"
	/>

	<!-- the menu opens under the input rather than over it -->
	<FormControl
		v-else-if="field.type === 'provider'"
		type="select"
		:variant="variant"
		:label="field.label"
		:description="field.description"
		:required="field.required"
		:options="providerOptions"
		:model-value="doc[field.name] || null"
		:disabled="disabled"
		:placeholder="__('Select…')"
		side="bottom"
		@update:model-value="(value: unknown) => (doc[field.name] = value ?? '')"
	/>

	<FormControl
		v-else-if="field.type === 'textarea'"
		type="textarea"
		:variant="variant"
		class="[&_textarea]:text-md [&_textarea]:leading-normal"
		:label="field.label"
		:description="field.description"
		:required="field.required"
		:rows="field.rows ?? 4"
		:placeholder="field.placeholder"
		:model-value="doc[field.name] ?? ''"
		:disabled="disabled"
		@update:model-value="(value: unknown) => (doc[field.name] = value)"
	/>

	<!-- with a provider, its models are offered; any other id can still be typed -->
	<FormControl
		v-else-if="field.type === 'model_id' && (modelsLoading || known.length)"
		type="combobox"
		:variant="variant"
		:label="field.label"
		:description="field.description"
		:required="field.required"
		:placeholder="field.placeholder"
		v-model:query="typed"
		:filterable="false"
		:loading="modelsLoading"
		:options="modelOptions"
		:model-value="doc[field.name] || null"
		:disabled="disabled"
		@update:model-value="pickModel"
	/>

	<FormControl
		v-else
		:type="inputType"
		:variant="variant"
		:label="field.label"
		:description="zeroNote || field.description"
		:required="field.required"
		:placeholder="field.placeholder"
		:model-value="inputValue"
		:disabled="disabled"
		@update:model-value="setInput"
		@change="clearZero"
	/>
</template>

<script setup lang="ts">
import { refDebounced } from "@vueuse/core";
import { Button, FileUploader, FormControl, FormLabel, Switch } from "frappe-ui";
import { computed, defineAsyncComponent, ref, watch, type PropType } from "vue";
import { translate as __ } from "../../utils/translate";
import { call, useFlowSettingsHost } from "./host";
import { searchLinks, type LinkOption } from "./links";
import type { Field, FlowDoc } from "./specs";

// CodeMirror loads only when a code field shows
const CodeField = defineAsyncComponent(() => import("./CodeField.vue"));

const props = defineProps({
	field: { type: Object as PropType<Field>, required: true },
	doc: { type: Object as PropType<FlowDoc>, required: true },
	disabled: { type: Boolean, default: false },
	variant: { type: String as PropType<"subtle" | "outline">, default: "outline" },
});
const page = useFlowSettingsHost();

// numbers read with separators; everything else as it is
const readonlyText = computed(() => {
	const value = props.doc[props.field.name];
	if (value == null || value === "") return "";
	return typeof value === "number" ? value.toLocaleString() : String(value);
});

const INPUT_TYPES: Record<string, "number" | "password" | "url"> = {
	int: "number",
	password: "password",
	url: "url",
};
const inputType = computed(() => INPUT_TYPES[props.field.type] ?? "text");

// an int's placeholder stands for 0, e.g. "No limit"
const inputValue = computed(() => {
	const value = props.doc[props.field.name];
	if (props.field.type === "int" && props.field.placeholder && !value) return "";
	return value ?? "";
});
// a typed 0 gets a note under the field, e.g. "Cannot be 0. Using the default."
const zeroNote = ref("");
function setInput(value: string | number) {
	const { field, doc } = props;
	if (field.type !== "int") return (doc[field.name] = value);
	doc[field.name] = Number(value) || 0;
	// the cleared input reports "" next, so only a real number takes the note away
	if (Number(value)) zeroNote.value = "";
	else if (String(value) !== "") zeroNote.value = field.zeroMessage ?? "";
}
// and goes back to the placeholder; the input keeps it when the value was 0 already
function clearZero(event: Event) {
	const input = event.target as HTMLInputElement;
	if (props.field.type === "int" && props.field.placeholder && !Number(input.value)) {
		input.value = "";
	}
}

// a saved provider the list leaves out still shows as itself
const providerOptions = computed(() => {
	const value = props.doc[props.field.name];
	const options = props.field.options as LinkOption[];
	return !value || options.some((option) => option.value === value)
		? options
		: [...options, { label: String(value), value: String(value) }];
});

// The current options stay while another query loads; selected values are always offered.
// A read-only field searches only for its values' labels, so not where the search is refused:
// it shows the names as they are.
const linkQuery = ref("");
const debouncedLinkQuery = refDebounced(linkQuery, 300);
const searched = computed(() =>
	props.disabled && !page.can(props.field.link!, "read") ? null : props.field.link
);
const links = ref<LinkOption[]>([]);
const linksLoading = ref(!!searched.value); // until the first results arrive
const linksError = ref("");
const options = computed(() => {
	const value = props.doc[props.field.name];
	const selected = (Array.isArray(value) ? value : value ? [value] : []) as string[];
	return [
		...links.value,
		...selected
			.filter((name) => !links.value.some((option) => option.value === name))
			.map((name) => ({ value: name, label: name })),
	];
});
// a read-only multi-link lists only its picks, each disabled
const picked = computed(() =>
	((props.doc[props.field.name] ?? []) as string[]).map((name) => ({
		...options.value.find((option) => option.value === name),
		disabled: true,
	}))
);
watch(
	[searched, debouncedLinkQuery],
	async ([doctype, query], _, onCleanup) => {
		let stale = false;
		onCleanup(() => (stale = true));
		linksError.value = "";
		if (!doctype) {
			linksLoading.value = false;
			return;
		}
		try {
			const search = (text: string) =>
				searchLinks(doctype, text, props.doc.doctype, props.field.filters);
			// the input holds the pick's own label until something is typed, which is not a search:
			// the menu opens on every option, with the pick's label when it isn't among the first
			const value = props.doc[props.field.name];
			const pick = options.value.find((option) => option.value === value);
			const untouched = !!query && query === pick?.label;
			const unnamed = untouched && pick.label === pick.value;
			const [data, named] = await Promise.all([
				search(untouched ? "" : query),
				unnamed ? search(query) : [],
			]);
			if (stale) return;
			const isPick = (option: LinkOption) => option.value === value;
			links.value =
				untouched && !data.some(isPick) ? [...data, named.find(isPick) ?? pick] : data;
		} catch (err) {
			if (!stale) linksError.value = (err as Error).message;
		} finally {
			if (!stale) linksLoading.value = false;
		}
	},
	{ immediate: true }
);

// a linked provider's models (ids with its prefix), offered in the model id dropdown;
// an answer for a provider no longer picked is dropped
const known = ref<string[]>([]);
const modelsLoading = ref(false);
watch(
	() => (props.field.type === "model_id" && !props.disabled ? props.doc.provider : null),
	async (provider, _, onCleanup) => {
		let stale = false;
		onCleanup(() => (stale = true));
		known.value = [];
		modelsLoading.value = !!provider;
		if (!provider) return;
		const models = await call<string[]>(
			"frappe.flow.doctype.flow_model.flow_model.get_provider_models",
			{ provider }
		).catch((): string[] => []);
		if (stale) return;
		// no list means a plain input: keep what was typed meanwhile
		if (!models.length && typed.value.trim()) pickModel(typed.value.trim());
		known.value = models;
		modelsLoading.value = false;
	},
	{ immediate: true }
);
// the list is filtered here, a beat after typing, rather than on every keystroke
const typed = ref("");
const debouncedTyped = refDebounced(typed, 150);
const modelOptions = computed(() => {
	const q = debouncedTyped.value.trim().toLowerCase();
	const prefix = `${props.doc.provider}/`;
	return [
		...known.value
			.map((model) => ({ label: model.slice(prefix.length), value: model }))
			.filter((option) => !q || option.label.toLowerCase().includes(q)),
		{
			type: "custom",
			key: "typed",
			label: __("Use the typed id"),
			condition: ({ query }: { query: string }) =>
				!!query.trim() && !known.value.includes(prefix + query.trim()),
			onClick: ({ query }: { query: string }) => pickModel(query.trim()),
		},
	];
});
function pickModel(value: string | null) {
	props.doc[props.field.name] = value ?? "";
	typed.value = "";
}

const fileTypes = computed(() =>
	(page.state.boot.file_types ?? []).map((ext) => `.${ext}`).join(",")
);
const fileName = computed(() =>
	String(props.doc[props.field.name] ?? "")
		.split("/")
		.pop()
);
</script>
