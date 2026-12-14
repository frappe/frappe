<template>
	<Tabs v-model="tab" class="relative flex min-h-0 flex-1 flex-col">
		<!-- the pages under the tabs show no heading; a record's page hides the tabs -->
		<SettingsHeader v-show="!record" class="max-md:px-4">
			<div class="flex items-start justify-between gap-4">
				<div class="flex min-w-0 flex-col gap-1">
					<div class="flex min-w-0 items-center gap-2">
						<h2 class="text-lg font-semibold text-ink-gray-8">
							{{ title || __("Knowledge") }}
						</h2>
						<!-- the Settings tab's form has no heading of its own -->
						<Badge
							v-if="dirty && !record"
							variant="subtle"
							theme="amber"
							size="sm"
							:label="__('Unsaved')"
						/>
					</div>
					<p class="text-base text-ink-gray-6">{{ DESCRIPTION }}</p>
				</div>
				<!-- the open tab's page teleports its actions here -->
				<div ref="actions" class="flex shrink-0 items-center gap-3" />
			</div>
			<TabList class="mt-6">
				<TabTrigger v-for="item in tabs" :key="item.value" v-bind="item" />
			</TabList>
		</SettingsHeader>
		<TabPanel
			v-for="item in tabs"
			:key="item.value"
			:value="item.value"
			class="flex min-h-0 flex-1 flex-col data-[state=inactive]:hidden"
		>
			<DocForm
				v-if="item.value === 'settings'"
				:spec="specs.knowledge_settings"
				:title="title || __('Knowledge')"
			/>
			<DocPanel
				v-else
				:spec="item.value === 'bases' ? specs.knowledge_bases : specs.knowledge_sources"
				:filters="filters"
				:title="title || __('Knowledge')"
				icon="lucide-database"
			>
				<template v-if="item.value === 'sources'" #filters>
					<!-- the select fills its parent; the wrapper gives it a width -->
					<div class="w-56 max-md:order-last max-md:w-full">
						<FormControl
							v-model="base"
							v-model:query="baseQuery"
							type="combobox"
							:filterable="false"
							:error="error"
							variant="outline"
							:options="baseOptions"
						/>
					</div>
				</template>
			</DocPanel>
		</TabPanel>
	</Tabs>
</template>

<script setup lang="ts">
import { refDebounced } from "@vueuse/core";
import {
	Badge,
	FormControl,
	SettingsHeader,
	TabList,
	TabPanel,
	TabTrigger,
	Tabs,
	type TabValue,
} from "frappe-ui";
import { computed, provide, ref, useTemplateRef, watch } from "vue";
import { translate as __ } from "../../utils/translate";
import DocForm from "./DocForm.vue";
import DocPanel from "./DocPanel.vue";
import { FLOW_SETTINGS_TABS, useFlowSettingsHost } from "./host";
import { searchLinks, type LinkOption } from "./links";
import { getSpecs } from "./specs";

defineProps<{ title?: string; dirty?: boolean }>();
// recomputed when the host's messages change, so a late or new language shows
const specs = computed(getSpecs);

const DESCRIPTION = __("Sources agents can search.");

const page = useFlowSettingsHost();
const tabs = computed(() =>
	[
		{ label: __("Bases"), value: "bases" },
		{ label: __("Sources"), value: "sources" },
		page.can("Flow Knowledge Settings", "read")
			? { label: __("Settings"), value: "settings" }
			: null,
	].filter((option) => option !== null)
);
const tab = ref<TabValue>("bases");
const record = ref(false);
const actions = useTemplateRef<HTMLElement>("actions");
// its tab pages have no text of their own, so the header keeps Knowledge's
provide(FLOW_SETTINGS_TABS, { on: computed(() => true), record, actions, description: ref("") });

const base = ref("");
const baseQuery = ref("");
const query = refDebounced(baseQuery, 300);
const bases = ref<LinkOption[]>([]);
const error = ref("");
watch([tab, query], async ([value, text], _, onCleanup) => {
	let stale = false;
	onCleanup(() => (stale = true));
	if (value !== "sources") return;
	error.value = "";
	try {
		const data = await searchLinks("Flow Knowledge Base", text, "Flow Knowledge Source");
		if (!stale) bases.value = data;
	} catch (err) {
		if (!stale) error.value = (err as Error).message;
	}
});
const baseOptions = computed(() => [
	{ label: __("All knowledge bases"), value: "" },
	...bases.value,
	...(base.value && !bases.value.some((option) => option.value === base.value)
		? [{ label: base.value, value: base.value }]
		: []),
]);
const filters = computed(() =>
	tab.value === "sources" && base.value ? { knowledge_base: base.value } : {}
);
</script>
