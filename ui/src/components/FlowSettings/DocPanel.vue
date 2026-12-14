<template>
	<DocForm
		v-if="mode === 'form'"
		:spec="spec"
		:name="editing"
		:title="editing ? __('Edit {0}', [spec.singular]) : __('New {0}', [spec.singular])"
		:back="__('Back to {0}', [spec.label.toLowerCase()])"
		@saved="saved"
		@deleted="changed"
		@close="mode = 'list'"
	/>
	<SettingsPage v-else :title="title || spec.label" :description="description">
		<template v-if="canCreate" #actions>
			<!-- text in the slot, not `label`: frappe-ui 1.0 lets `label` override aria-label -->
			<Button
				variant="solid"
				icon-left="lucide-plus"
				:aria-label="__('New {0}', [spec.singular])"
				@click="edit(null)"
			>
				{{ __("New") }}
			</Button>
		</template>
		<!-- the app filter hides site-wide records, so say where they are -->
		<Alert
			v-if="app && spec.byApp"
			class="mb-4"
			:title="__('{0} from Frappe and other apps show in Flow.', [spec.label])"
			:primary-action="{ label: __('Open Flow'), onClick: openFlow }"
		/>
		<!-- as in SLA: a search once the list is long; when narrow, a filter takes its own row -->
		<div v-if="searchable || $slots.filters" class="mb-4 flex flex-wrap items-center gap-2">
			<!-- the x sits in the suffix, so the input pads its text clear of it -->
			<FormControl
				v-if="searchable"
				ref="search"
				v-model="query"
				type="text"
				variant="outline"
				class="min-w-0 flex-1"
				:placeholder="__('Search')"
			>
				<template #prefix>
					<span class="lucide-search size-4 text-ink-gray-5" aria-hidden="true" />
				</template>
				<template v-if="query" #suffix>
					<!-- smaller than the field, ring drawn inside: hover and focus leave the field's border -->
					<Button
						icon="lucide-x"
						variant="ghost"
						size="xs"
						:aria-label="__('Clear search')"
						class="-me-1 focus-visible:-outline-offset-2"
						@click="clearSearch"
					/>
				</template>
			</FormControl>
			<slot name="filters" />
		</div>
		<template v-if="(loading && !loaded) || (!rows.length && !error)" #center>
			<LoadingText
				v-if="loading && !loaded"
				class="flow-late-reveal"
				:text="__('Loading…')"
			/>
			<!-- Helpdesk's badge empty state; the dark dialog is gray-1 itself, so dark takes gray-2 -->
			<div v-else data-empty-state class="flex flex-col items-center gap-4 text-center">
				<div
					class="flex size-14.5 items-center justify-center rounded-full bg-surface-gray-1 dark:bg-surface-gray-2"
				>
					<span :class="[icon, 'size-6 text-ink-gray-6']" aria-hidden="true" />
				</div>
				<div class="flex flex-col items-center gap-1">
					<p class="text-base-medium text-ink-gray-6">
						{{ __("No {0} found", [spec.label.toLowerCase()]) }}
					</p>
					<p v-if="query || canCreate" class="max-w-60 text-p-sm text-ink-gray-5">
						{{ query ? __("Try a different search.") : __("Add one to get started.") }}
					</p>
				</div>
			</div>
		</template>
		<!-- text and dividers keep the page's edges; only the hover reaches past them -->
		<div v-if="rows.length" class="-mx-2">
			<!-- a narrow frame (Flow's panel counts its own width) folds the column away -->
			<div
				class="mx-2 flex gap-3 border-b border-outline-gray-2 pb-2 text-sm text-ink-gray-5 max-md:hidden"
			>
				<span class="flex-1">{{ __("Name") }}</span>
				<span v-if="hasEnabled" class="w-16">{{ __("Enabled") }}</span>
			</div>
			<ul>
				<li
					v-for="row in rows"
					:key="row.name"
					class="relative flex items-center gap-3 rounded-4 px-2 after:absolute after:inset-x-2 after:bottom-0 after:border-b after:border-outline-gray-1 last:after:hidden hover:bg-surface-gray-1 has-[>button:first-child:focus-visible]:ring-2 has-[>button:first-child:focus-visible]:ring-outline-gray-3"
				>
					<button
						type="button"
						class="min-w-0 flex-1 py-2.5 text-left focus-visible:outline-none"
						@click="edit(row.name!)"
					>
						<span class="flex items-center gap-2">
							<span class="min-w-0 truncate text-base-medium text-ink-gray-8">{{
								row[spec.titleField ?? "name"] || row.name
							}}</span>
							<Badge
								v-if="notice(row)"
								theme="gray"
								size="sm"
								class="flex-none"
								:label="__('Unavailable')"
								:title="notice(row)"
							/>
						</span>
						<span
							v-if="spec.subtitle?.(row)"
							class="mt-1 block truncate text-sm text-ink-gray-5"
							>{{ spec.subtitle(row) }}</span
						>
					</button>
					<div v-if="hasEnabled" class="md:w-16">
						<Switch
							:model-value="Boolean(row.enabled)"
							:disabled="!canWrite"
							:aria-label="
								__('{0} on', [row[spec.titleField ?? 'name'] || row.name])
							"
							@update:model-value="(on) => setEnabled(row, on)"
						/>
					</div>
				</li>
			</ul>
		</div>
		<ErrorMessage :message="error" class="mt-3" />
		<Button
			v-if="hasMore || error"
			class="mt-3"
			variant="outline"
			:label="error ? __('Retry') : __('Load more')"
			:loading="loading"
			@click="load(true)"
		/>
	</SettingsPage>
</template>

<script setup lang="ts">
import { Alert, Badge, Button, ErrorMessage, FormControl, LoadingText, Switch } from "frappe-ui";
import { computed, ref, watch, type PropType } from "vue";
import { translate as __ } from "../../utils/translate";
import DocForm from "./DocForm.vue";
import { useFlowSettingsHost } from "./host";
import { useRecordList } from "./records";
import SettingsPage from "./SettingsPage.vue";
import type { FlowDoc, Spec } from "./specs";

// One doctype's settings page: its list under the section heading, or one record's form
// as a page of its own.
const props = defineProps({
	spec: { type: Object as PropType<Spec>, required: true },
	filters: { type: Object as PropType<Record<string, unknown>>, default: () => ({}) },
	title: { type: String, default: "" }, // the section heading; the spec's label by default
	description: { type: String, default: "" },
	app: { type: String, default: undefined }, // lists only this app's records and the site's
	icon: { type: String, default: "" }, // the settings nav's icon for this list, when it is empty
});
const page = useFlowSettingsHost();

// a blank record when one was asked for from outside settings ("Add a skill"), else the list
const mode = ref(page.takeNewRecord(props.spec.key) ? "form" : "list");
const editing = ref<string | null>(null);
const query = ref("");
const search = ref<{ focus: () => void } | null>(null);
// the x unmounts once the query is empty, so focus would drop to the page body
function clearSearch() {
	query.value = "";
	search.value?.focus();
}
const canCreate = computed(() => page.can(props.spec.doctype, "create"));
const canWrite = computed(() => page.can(props.spec.doctype, "write"));
const {
	rows,
	loaded,
	loading,
	error,
	hasMore,
	hasEnabled,
	debouncedQuery,
	load,
	drop,
	setEnabled,
} = useRecordList(props.spec, { query, filters: () => props.filters, app: () => props.app });
// Measured only on an unsearched load: a cleared search keeps the narrowed rows until the
// debounced reload, and hiding the box then would drop the user's focus.
const full = ref(false);
watch([rows, hasMore], () => {
	if (!debouncedQuery.value.trim()) full.value = rows.value.length > 9 || hasMore.value;
});
const searchable = computed(() => !!query.value || full.value);

// why a record can't be used, when its spec knows one
function notice(row: FlowDoc) {
	return props.spec.notice?.(row, page.state.boot) ?? "";
}

function edit(name: string | null) {
	editing.value = name;
	mode.value = "form";
}

// a save stays on the form, now editing the saved record
function saved(doc: FlowDoc) {
	editing.value = doc.name!;
	load();
}

function openFlow() {
	window.open("/flow", "_blank", "noopener");
}

function changed() {
	mode.value = "list";
	drop(editing.value);
}
</script>
