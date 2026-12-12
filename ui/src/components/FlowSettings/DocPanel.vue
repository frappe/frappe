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
		<slot name="tabs" />
		<!-- a narrow frame's search fills the row beside the button; a filter takes a row of its own -->
		<div class="mb-3 flex flex-wrap items-center gap-2 pt-1">
			<FormControl
				v-model="query"
				type="text"
				variant="outline"
				:placeholder="__('Search')"
				class="w-56 max-md:min-w-0 max-md:flex-1"
			/>
			<slot name="filters" />
			<span class="flex-1 max-md:hidden" />
			<Button
				v-if="canCreate"
				variant="solid"
				:label="__('New {0}', [spec.singular])"
				@click="edit(null)"
			/>
		</div>
		<div
			v-if="loading && !loaded"
			class="flow-late-reveal flex items-center justify-center gap-2 py-8 text-sm text-ink-gray-5"
		>
			<LoadingIndicator class="h-[1.15em] w-[1.15em]" />
			{{ __("Loading…") }}
		</div>
		<div
			v-else-if="!rows.length && !error"
			class="rounded-6 border border-dashed border-outline-gray-2 py-10 text-center text-sm text-ink-gray-5"
		>
			{{ __("No {0} yet.", [spec.label.toLowerCase()]) }}
		</div>
		<ul
			v-else
			class="divide-y divide-outline-gray-1 overflow-hidden rounded-6 border border-outline-gray-2"
		>
			<li v-for="row in rows" :key="row.name">
				<button
					class="flex w-full items-center gap-3 px-3 py-2.5 text-left hover:bg-surface-gray-1"
					@click="edit(row.name)"
				>
					<span class="min-w-0 flex-1">
						<span class="block truncate text-base-medium text-ink-gray-9">{{
							row[spec.titleField] || row.name
						}}</span>
						<span
							v-if="spec.subtitle?.(row)"
							class="mt-1 block truncate text-xs text-ink-gray-5"
							>{{ spec.subtitle(row) }}</span
						>
					</span>
					<Badge
						v-if="notice(row)"
						theme="gray"
						:label="__('Unavailable')"
						:title="notice(row)"
					/>
					<Badge
						v-else-if="hasEnabled"
						:theme="row.enabled ? 'green' : 'gray'"
						:label="row.enabled ? __('Enabled') : __('Disabled')"
					/>
				</button>
			</li>
		</ul>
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
import { Badge, Button, ErrorMessage, FormControl, LoadingIndicator } from "frappe-ui";
import { computed, ref, type PropType } from "vue";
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
});
const page = useFlowSettingsHost();

// a blank record when one was asked for from outside settings ("Add a skill"), else the list
const mode = ref(page.takeNewRecord(props.spec.key) ? "form" : "list");
const editing = ref<string | null>(null);
const query = ref("");
const canCreate = computed(() => page.can(props.spec.doctype, "create"));
const { rows, loaded, loading, error, hasMore, hasEnabled, load, drop } = useRecordList(
	props.spec,
	{ query, filters: () => props.filters }
);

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

function changed() {
	mode.value = "list";
	drop(editing.value);
}
</script>
